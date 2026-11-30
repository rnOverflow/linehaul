import os

# Tests drive simulated time themselves and never train or load the model unless a test asks.
os.environ.setdefault("LINEHAUL_AUTOSTART", "0")
os.environ.setdefault("LINEHAUL_MODEL", "off")
