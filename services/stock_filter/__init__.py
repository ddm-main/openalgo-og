"""The day's stock list: filters run over NSE shares once a day, and again as the day goes on.

``filters`` decides and does no I/O. ``nse_daily`` loads NSE's end-of-day file,
``scan`` builds the list, and ``schedule`` says when each of them runs. Nothing
here places an order.
"""
