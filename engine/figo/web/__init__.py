"""``figo web``: run the figure flow from a browser.

A local server drives one ``pi --mode rpc`` with the figo extension and relays
between it and the page: pi's session events, figo's notes, and the
extension's dialogs go to the browser over Server-Sent Events; the page sends
prompts, steers, stops, and dialog answers back. figo, the extension's run
rules, resume, and the gate are unchanged: the page only shows and relays
(``docs/web.md``).

FastAPI and uvicorn are the ``web`` extra, imported only inside this package.
"""
