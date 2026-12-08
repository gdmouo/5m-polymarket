import threading
import tkinter as tk
from tkinter import ttk, messagebox
import json
import datetime as dt

from config import (
    MACHINE_A_ORDER_HISTORY_FILE,
    MACHINE_B_ORDER_HISTORY_FILE,
    MACHINE_C_ORDER_HISTORY_FILE,
    MACHINE_D_ORDER_HISTORY_FILE,
    SETTINGS_FILE,
    BTC_S_TICKER,
    ETH_S_TICKER,
    SOL_S_TICKER,
    XRP_S_TICKER,
    FULL_KELLY,
    HALF_KELLY,
    QUARTER_KELLY,
    LOGONORMAL,
    EMPIRICAL,
   # LOG_EMP,
    DEMO,
    PRODUCTION,
    IMMEDIATE_OR_CANCEL,
    GOOD_TILL_CANCELED,
    FILL_OR_KILL,
    ExecutionLoopParams
)
from loop_machine import (
    LoopMachine
)

from polymarket_us import PolymarketUS

class LoopApp:
    def __init__(self, root):
        self.root = root
        self.root.title('Crypto 5M Market Polymarket Bot')
        self.root.state('zoomed')
        self.root.minsize(680, 450)    
        self.api = None
        self.balance = 0

        self.refresh_thread = threading.Event()
        self.refresh_running = False
        self.portfolio = None

        self.build_ui()
        params = self.load_settings()

        self.machine_a = LoopMachine(root, self.panel2, self, params, MACHINE_A_ORDER_HISTORY_FILE, BTC_S_TICKER)
        self.machine_b = LoopMachine(root, self.panel3, self, params, MACHINE_B_ORDER_HISTORY_FILE, ETH_S_TICKER)
        self.machine_c = LoopMachine(root, self.panel4, self, params, MACHINE_C_ORDER_HISTORY_FILE, SOL_S_TICKER)
        self.machine_d = LoopMachine(root, self.panel5, self, params, MACHINE_D_ORDER_HISTORY_FILE, XRP_S_TICKER)

        self.machines_running = False
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def close(self):
        if self.machines_running:
            self.execute_machines()
        self.refresh_thread.set()
        self._finish_close()

    def _finish_close(self):
        machines = (self.machine_a, self.machine_b, self.machine_c, self.machine_d)
        if self.refresh_running or any(machine.loop_running for machine in machines):
            self.root.after(100, self._finish_close)
            return
        self.root.destroy()

    def run_worker(self, job, success, error=None):
        def worker():
            try:
                result = job()
            except Exception as exc:
                self.root.after(0, lambda e=str(exc):
                                (error(e) if error else self.send_error(e)))
            else:
                self.root.after(0, lambda result=result: success(result))
        threading.Thread(target=worker, daemon=True).start()

    def build_ui(self):
        self.build_layout()
        self.build_auth()
        self.build_settings_ui()

    def build_settings_ui(self):
        frame = ttk.Frame(self.panel1)
        frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0), pady=6)

        frame.columnconfigure(0, weight=1, uniform="overview")
        frame.columnconfigure(1, weight=1, uniform="overview")
        frame.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(frame, text="Machine settings", padding=8)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 4))

        right = ttk.LabelFrame(frame, text="Extensions", padding=8)
        right.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

        row = ttk.Frame(left); row.pack(fill='x', pady=(6, 2))
        self.execute_loop_button = ttk.Button(row, text='Execute', command=self.execute_machines)
        self.execute_loop_button.pack(side='left')
        ttk.Label(row, text='Run every: ').pack(side='left', padx=12)
        self.sec_entry = ttk.Entry(
                row,
                width=10,
            )
        self.sec_entry.pack(side='left', fill='x', expand=False)
        self.sec_entry.insert(0, '5')
        ttk.Label(row, text='seconds').pack(side='left', padx=12)

        self.enable_m_a = tk.BooleanVar(value=True)
        self.enable_m_a_checkbox = ttk.Checkbutton(
            row,
            text="BTC",
            variable=self.enable_m_a,
            command=None
        )
        self.enable_m_a_checkbox.pack(side='left')

        self.enable_m_b = tk.BooleanVar(value=True)
        self.enable_m_b_checkbox = ttk.Checkbutton(
            row,
            text="ETH",
            variable=self.enable_m_b,
            command=None
        )
        self.enable_m_b_checkbox.pack(side='left')

        self.enable_m_c = tk.BooleanVar(value=True)
        self.enable_m_c_checkbox = ttk.Checkbutton(
            row,
            text="SOL",
            variable=self.enable_m_c,
            command=None
        )
        self.enable_m_c_checkbox.pack(side='left')

        self.enable_m_d = tk.BooleanVar(value=True)
        self.enable_m_d_checkbox = ttk.Checkbutton(
            row,
            text="XRP",
            variable=self.enable_m_d,
            command=None
        )
        self.enable_m_d_checkbox.pack(side='left')

        row = ttk.Frame(left); row.pack(fill='x', pady=(6, 2))
        ttk.Label(row, text='Manual bankroll').pack(side='left')
        self.bal_min_entry = ttk.Entry(row, width=7)
        self.bal_min_entry.pack(side='left', padx=5)
        ttk.Label(row, text='Balance minimum').pack(side='left')
        self.bal_max_entry = ttk.Entry(row, width=7)
        self.bal_max_entry.pack(side='left', padx=5)

        row = ttk.Frame(left); row.pack(fill='x', pady=(6, 2))
        ttk.Label(row, text='Edge min:').pack(side='left')
        self.edge_min_entry = ttk.Spinbox(row, from_=0, to=1, increment=0.01,width=7)
        self.edge_min_entry.set(0)
        #spin.pack(padx=12, pady=12)
        #ttk.Entry(row, width=7)
        self.edge_min_entry.pack(side='left', padx=5)

        ttk.Label(row, text='Market wait time').pack(side='left')
        self.market_wait_time = ttk.Entry(row, width=7)
        self.market_wait_time.insert(0, '12')
        self.market_wait_time.pack(side='left', padx=5)

        row = ttk.Frame(left); row.pack(fill='x', pady=(6, 2))
        ttk.Label(row, text='Estimation method: ', width = 17).pack(side='left')
        
        self.estimation_method = tk.StringVar(value=LOGONORMAL)

        self.estimation_method_combo = ttk.Combobox(
        row,
        textvariable=self.estimation_method,
        values=[
            LOGONORMAL,EMPIRICAL#,LOG_EMP
        ],
        state="readonly",
        width=18
        )
        self.estimation_method_combo.pack(side="left")

        row = ttk.Frame(left); row.pack(fill='x', pady=(6, 2))
        ttk.Label(row, text="Kelly Fraction:", width=14).pack(side="left")
        self.kelly_fraction = tk.StringVar(value=QUARTER_KELLY)
        self.kelly_fraction_combo = ttk.Combobox(
        row,
        textvariable=self.kelly_fraction,
        values=[
            FULL_KELLY,
            HALF_KELLY,
            QUARTER_KELLY,
        ],
        state="readonly",
        width=18
        )
        self.kelly_fraction_combo.pack(side="left")

        row = ttk.Frame(left); row.pack(fill='x')
        ttk.Label(row, text='Take profit %').pack(side='left')
        self.tp_entry = ttk.Entry(row, width=7)
        self.tp_entry.insert(0, '50')
        self.tp_entry.pack(side='left', padx=5)
        ttk.Label(row, text='Stop loss %').pack(side='left')
        self.sl_entry = ttk.Entry(row, width=7)
        self.sl_entry.insert(0, '50')
        self.sl_entry.pack(side='left', padx=5)

        row = ttk.Frame(right); row.pack(fill='x')
        self.extension_a_bool = tk.BooleanVar(value=False)
        self.extension_a_checkbox = ttk.Checkbutton(
            row,
            text="Use manual bankroll",
            variable=self.extension_a_bool,
            command=None
        )
        self.extension_a_checkbox.pack(side='left')

        row = ttk.Frame(right); row.pack(fill='x')
        self.extension_b_bool = tk.BooleanVar(value=False)
        self.extension_b_checkbox = ttk.Checkbutton(
            row,
            text="<= 50 first half, >= 50 second half.",
            variable=self.extension_b_bool,
            command=None
        )
        self.extension_b_checkbox.pack(side='left')

        row = ttk.Frame(right); row.pack(fill='x')
        self.extension_c_bool = tk.BooleanVar(value=False)
        self.extension_c_checkbox = ttk.Checkbutton(
            row,
            text="Use total fees per contract when checking edge",
            variable=self.extension_c_bool,
            command=None
        )
        self.extension_c_checkbox.pack(side='left')

        row = ttk.Frame(right); row.pack(fill='x')
        self.extension_d_bool = tk.BooleanVar(value=False)
        self.extension_d_checkbox = ttk.Checkbutton(
            row,
            text="50 cent minimum contract",
            variable=self.extension_d_bool,
            command=None
        )
        self.extension_d_checkbox.pack(side='left')

        row = ttk.Frame(right); row.pack(fill='x')
        self.extension_e_bool = tk.BooleanVar(value=False)
        self.extension_e_checkbox = ttk.Checkbutton(
            row,
            text="Check previous contract price",
            variable=self.extension_e_bool,
            command=None
        )
        self.extension_e_checkbox.pack(side='left')

    def build_layout(self):
        self.main_frame = ttk.Frame(self.root)
        self.main_frame.pack(fill="both", expand=True, padx=5, pady=5)
        self.main_frame.columnconfigure(0, weight=1)
        self.main_frame.rowconfigure(1, weight=1)

        self.panel1 = ttk.Frame(self.main_frame)
        self.panel1.grid(row=0, column=0, sticky="ew", pady=(0, 5))

        self.markets_frame = ttk.Frame(self.main_frame)
        self.markets_frame.grid(row=1, column=0, sticky="nsew")
        self.markets_frame.rowconfigure(0, weight=1)

        self.panel2 = ttk.Frame(self.markets_frame)
        self.panel3 = ttk.Frame(self.markets_frame)
        self.panel4 = ttk.Frame(self.markets_frame)
        self.panel5 = ttk.Frame(self.markets_frame)

        for column, panel in enumerate(
        (self.panel2, self.panel3, self.panel4, self.panel5)
        ):
            self.markets_frame.columnconfigure(column, weight=1, uniform="markets")
            panel.grid(row=0, column=column, sticky="nsew", padx=2)

        self.panel1.columnconfigure(1, weight=1)

    def start_refresh(self, api):
        self.refresh_running = True

        def worker():
            try:
                self.refresh_loop(api, 5)
            except Exception as exc:
                self.send_error('Error: ', exc)          
            finally:
                self.refresh_thread.set()
                self.refresh_running = False
                self.root.after(0, lambda: None)
        threading.Thread(target=worker, daemon=True).start()

    def refresh_loop(self, api, interval):
        while not self.refresh_thread.wait(interval):
            try:
                self.refresh_balance(api)
            except Exception:
                continue
            continue

    def build_auth(self):
        frame = ttk.LabelFrame(self.panel1, text="Polymarket API connection", padding=10)
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5), pady=6)

        self.balance_label = ttk.Label(frame, text='Available balance: —', font=('Segoe UI', 14, 'bold'))
        self.balance_label.pack(anchor='w')

        row = ttk.Frame(frame); row.pack(fill='x', pady=5)
        self.last_updated_label = ttk.Label(row, text='Last updated: -')
        self.last_updated_label.pack(side='left')
        
        row = ttk.Frame(frame); row.pack(fill='x', pady=5)
        
        ttk.Label(row, text='API Key ID:', width=14).pack(side='left')
        self.api_key_entry = ttk.Entry(row,width=30,show='*')
        self.api_key_entry.pack(side='left', fill='x', expand=False)
        row = ttk.Frame(frame); row.pack(fill='x', pady=3)
        ttk.Label(row, text='Secret key:', width=14).pack(side='left')
        self.private_key_path_entry = ttk.Entry(row, width=30,show='*')
        self.private_key_path_entry.pack(side='left', fill='x', expand=False)
        row = ttk.Frame(frame); row.pack(fill='x', pady=(6, 2))
        self.connect_button = ttk.Button(row, text='Connect', command=self.connect_to_api)
        self.connect_button.pack(side='left')
        self.api_connection_label = ttk.Label(row, text='Not connected', foreground='chocolate1')
        self.api_connection_label.pack(side='left', padx=12)

    def connect_to_api(self):
        api_key = self.api_key_entry.get().strip()
        private_path = self.private_key_path_entry.get().strip()
        self.api_connection_label.config(text='Connecting…')
        def job():
            api = PolymarketUS(
                key_id=api_key,
                secret_key=private_path
            )
            self.refresh_balance(api)
            return api
        def success(result):
            self.api = result
            self.api_connection_label.config(text='Connected')
            self.connect_button.configure(state='disabled')
            self.save_settings()
            if self.refresh_running == False:
                self.start_refresh(self.api)
        self.run_worker(job, success,
                        lambda error: (self.api_connection_label.config(text='Not connected'),
                                        self.send_error('Error: ', error)))

    def refresh_balance(self, api):
        self.portfolio = api.account.balances()['balances'][0]
        balance = self.portfolio['currentBalance']
        if not balance:
            raise ValueError('Balance cannot be retrieved')
        self.balance_label.config(text=f'Available balance: ${balance:.2f}')
        self.last_updated_label.config(text=f'Last updated (UTC): {dt.datetime.now(dt.timezone.utc)}')
        self.balance = balance

    def save_settings(self):
            settings = {
                "kalshi_api_key": self.api_key_entry.get().strip(),
                "pem_path": self.private_key_path_entry.get().strip(),
                "kelly_fraction": self.kelly_fraction.get(),
                "min_bal": str(self.bal_min_entry.get().strip()),
                "max_bal": str(self.bal_max_entry.get().strip()),
                "tp": str(self.tp_entry.get().strip()),
                "sl": str(self.sl_entry.get().strip()),
                "estimation_method": str(self.estimation_method.get()),
                "market_wait_time": str(self.market_wait_time.get()),
                "edge_minimum": str(self.edge_min_entry.get()),
                "machine_interval": str(self.sec_entry.get()),
                "extension_a": self.extension_a_bool.get(),
                "extension_b": self.extension_b_bool.get(),
                "extension_c": self.extension_c_bool.get(),
                "extension_d": self.extension_d_bool.get(),
                "extension_e": self.extension_e_bool.get(),
            }
    
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(SETTINGS_FILE, "w", encoding="utf-8") as file:
                json.dump(settings, file, indent=4)
    
    
    def load_settings(self):
        if not SETTINGS_FILE.exists():
            return

        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as file:
                settings = json.load(file)

            market_wait_time=settings.get("market_wait_time","")
            self.market_wait_time.delete(0, tk.END)
            self.market_wait_time.insert(
                0, market_wait_time
            )

            min_balance=settings.get("min_bal", "")
            self.bal_min_entry.delete(0, tk.END)
            self.bal_min_entry.insert(
                0, min_balance
            )

            max_balance=settings.get("max_bal", "")
            self.bal_max_entry.delete(0, tk.END)
            self.bal_max_entry.insert(
                0, max_balance
            )

            edge_minimum=settings.get("edge_minimum", "")
            self.edge_min_entry.delete(0, tk.END)
            self.edge_min_entry.insert(
                0, edge_minimum
            )

            tp=settings.get("tp", "")
            self.tp_entry.delete(0, tk.END)
            self.tp_entry.insert(
                0, tp
            )

            sl=settings.get("sl", "")
            self.sl_entry.delete(0, tk.END)
            self.sl_entry.insert(
                0, sl
            )

            estimation_method = settings.get("estimation_method")
            if estimation_method in (LOGONORMAL,EMPIRICAL):
                self.estimation_method.set(estimation_method)

            kelly_fraction = settings.get("kelly_fraction")
            if kelly_fraction in (QUARTER_KELLY,HALF_KELLY,FULL_KELLY):
                self.kelly_fraction.set(kelly_fraction)

            api_key=settings.get("kalshi_api_key", "")
            self.api_key_entry.delete(0, tk.END)
            self.api_key_entry.insert(
                0, api_key
            )

            private_key_path=settings.get("pem_path", "")
            self.private_key_path_entry.delete(0, tk.END)
            self.private_key_path_entry.insert(
                0, private_key_path
            )

            machine_interval=settings.get("machine_interval","")
            self.sec_entry.delete(0, tk.END)
            self.sec_entry.insert(
                0, machine_interval
            )

            extension_a=settings.get("extension_a", False)
            self.extension_a_bool.set(extension_a)

            extension_b=settings.get("extension_b", False)
            self.extension_b_bool.set(extension_b)

            extension_c=settings.get("extension_c", False)
            self.extension_c_bool.set(extension_c)

            extension_d=settings.get("extension_d", False)
            self.extension_d_bool.set(extension_d)

            extension_e=settings.get("extension_e", False)
            self.extension_e_bool.set(extension_e)

            return ExecutionLoopParams(
                kelly_fraction=kelly_fraction,
                minimum_balance=min_balance,
                maximum_balance=max_balance,
                estimation_method=estimation_method,
                market_wait_time=market_wait_time,
                edge_minimum=edge_minimum,
                machine_interval=machine_interval,
                tp=tp,
                sl=sl,
                extension_a=extension_a,
                extension_b=extension_b,
                extension_c=extension_c,
                extension_d=extension_d,
                extension_e=extension_e
            )    
        except (OSError, ValueError) as exc:
            self.send_error('Error: ',exc)

    def send_error(self, head, text):
        messagebox.showinfo(head, text)
        raise ValueError(text)

    def execute_machines(self):
        if self.machines_running:
            if self._next_machine_start is not None:
                self.root.after_cancel(self._next_machine_start)
                self._next_machine_start = None

            for machine in self._started_machines:
                machine.stop_execution_loop()
            self._started_machines.clear()

            self.machines_running = False
            self.execute_loop_button.config(text="Execute")
            self.reenable_all_ui_buttons()
            return

        enabled_machines = [
            machine
            for enabled, machine in (
                (self.enable_m_a, self.machine_a),
                (self.enable_m_b, self.machine_b),
                (self.enable_m_c, self.machine_c),
                (self.enable_m_d, self.machine_d),
            )
            if enabled.get()
        ]
        if not enabled_machines:
            return

        self.save_settings()
        params = self.load_settings()
        for machine in enabled_machines:
            machine.update_settings(params)

        stagger_ms = 1000
        self._next_machine_start = None
        self._started_machines = []
        self.machines_running = True
        self.execute_loop_button.config(text="Halt")
        self.disable_all_ui_buttons()

        def start_next(index):
            self._next_machine_start = None
            machine = enabled_machines[index]
            if machine.toggle_execution_loop():
                self._started_machines.append(machine)

            if index + 1 < len(enabled_machines):
                self._next_machine_start = self.root.after(
                    stagger_ms, start_next, index + 1
                )

        start_next(0)

    def reenable_all_ui_buttons(self):
        self.sec_entry.configure(state='normal')
        self.kelly_fraction_combo.configure(state='normal')
        self.bal_max_entry.configure(state='normal')
        self.bal_min_entry.configure(state='normal')
        self.estimation_method_combo.configure(state='normal')
        self.market_wait_time.configure(state='normal')
        self.edge_min_entry.configure(state='normal')
        self.extension_a_checkbox.state(["!disabled"])
        self.extension_b_checkbox.state(["!disabled"])
        self.extension_c_checkbox.state(["!disabled"])
        self.extension_d_checkbox.state(["!disabled"])
        self.extension_e_checkbox.state(["!disabled"])
        self.tp_entry.configure(state='normal')
        self.sl_entry.configure(state='normal')
        self.enable_m_a_checkbox.state(["!disabled"])
        self.enable_m_b_checkbox.state(["!disabled"])
        self.enable_m_c_checkbox.state(["!disabled"])
        self.enable_m_d_checkbox.state(["!disabled"])

    def disable_all_ui_buttons(self):
        self.sec_entry.configure(state='disabled')
        self.kelly_fraction_combo.configure(state='disabled')
        self.bal_max_entry.configure(state='disabled')
        self.bal_min_entry.configure(state='disabled')
        self.bal_min_entry.configure(state='disabled')
        self.estimation_method_combo.configure(state='disabled')
        self.market_wait_time.configure(state='disabled')
        self.edge_min_entry.configure(state='disabled')
        self.extension_a_checkbox.state(["disabled"])
        self.extension_b_checkbox.state(["disabled"])
        self.extension_c_checkbox.state(["disabled"])
        self.extension_d_checkbox.state(["disabled"])
        self.extension_e_checkbox.state(["disabled"])
        self.tp_entry.configure(state='disabled')
        self.sl_entry.configure(state='disabled')
        self.enable_m_a_checkbox.state(["disabled"])
        self.enable_m_b_checkbox.state(["disabled"])
        self.enable_m_c_checkbox.state(["disabled"])
        self.enable_m_d_checkbox.state(["disabled"])
   
