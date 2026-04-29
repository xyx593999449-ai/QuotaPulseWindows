from __future__ import annotations

import tkinter as tk

from quota_client import ConfigStore, QuotaService
from ui import QuotaPulseWindowsApp


def main() -> None:
    root = tk.Tk()
    config_store = ConfigStore()
    service = QuotaService(config_store)
    QuotaPulseWindowsApp(root, config_store, service)
    root.mainloop()


if __name__ == "__main__":
    main()

