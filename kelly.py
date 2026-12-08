class KellyCalculator:
    def calculate(self, estimate, price_cents, min_balance, multiplier):
        e = float(estimate)
        balance = float(min_balance)
        p = float(price_cents)

        if not 0 <= e <= 1:
            raise ValueError('Win probability percentage must be between 0 and 100%.')
        if p is None or not 0 < p < 1:
            raise ValueError('No executable ask quote is available.')
        if balance < 0:
            raise ValueError('Bankroll cannot be negative.')

        full_kelly = max(0, (e - p) / (1 - p))
        wager = balance * full_kelly * multiplier
        return wager