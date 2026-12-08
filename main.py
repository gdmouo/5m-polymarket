import tkinter as tk

from app import (
    LoopApp
)

def main():
    root = tk.Tk()
    LoopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()