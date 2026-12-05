"""Desktop controls for opening, pairing and sharing local workbooks."""
import json
import os
import queue
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk


def _time(value):
    return datetime.fromisoformat(value).astimezone().strftime("%b %d, %H:%M") if value else "Waiting for first connection"


def _result(value):
    if value is None:
        return "Deleted"
    if isinstance(value, dict) and "timestamp" in value:
        return " · ".join(f"{k.replace('_',' ')} {v}" for k,v in value.items() if k not in ("id","timestamp") and v not in ("", None))
    if isinstance(value, dict):
        return json.dumps(value,ensure_ascii=False,sort_keys=True)
    return str(value)


class DesktopSync:
    def __init__(self, app, shortcut):
        self.app, self.shortcut = app, shortcut
        self.root = app.root
        self.settings = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config") / "fitness-index" / "sharing"
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workbook-sharing")
        self.done = queue.Queue()
        self.service = self.window = None
        self.closed = False
        self.pending = 0
        self.due = self.pair_due = 0
        self.status = {}
        self.nearby = {}
        self.pairing = False
        self.active = self.settings.is_dir()
        self.shortcut.configure(command=self.open)
        self.timer = self.root.after(180, self.tick)

    def _call(self, action, args):
        if self.service is None:
            from peer_service import open_service
            self.service = open_service(self.settings)
        return self.service.call(action, args)

    def run(self, action, args=None, then=None, silent=False):
        if self.closed:
            return
        self.pending += 1
        future = self.worker.submit(self._call, action, args or {})
        future.add_done_callback(lambda result: self.done.put((result, then, silent)))

    def tick(self):
        if self.closed:
            return
        try:
            while True:
                future, then, silent = self.done.get_nowait()
                self.pending -= 1
                try:
                    value = future.result()
                    if then:
                        then(value)
                except Exception as exc:
                    self.shortcut.configure(text="Device sync · Check status")
                    if self.window:
                        self.note.set(str(exc))
                        if not silent:
                            messagebox.showerror("Device sync", str(exc), parent=self.window)
        except queue.Empty:
            pass
        now = time.monotonic()
        if self.active and not self.pending:
            if self.pairing and now >= self.pair_due:
                self.pair_due = now + 1.5
                self.run("pair_poll", then=self._near, silent=True)
            elif now >= self.due:
                self.due = now + (4 if self.window else 15)
                self.run("status", {"path":str(self.app.repo.path)}, self._update, True)
        self.timer = self.root.after(180, self.tick)

    def close(self):
        self.closed = True
        self.root.after_cancel(self.timer)
        if self.window:
            self.window.destroy()
        def stop():
            if self.service:
                self.service.close()
        self.worker.submit(stop)
        self.worker.shutdown(wait=False)

    def _dismiss(self):
        if self.pairing:
            self.run("pair_close", silent=True)
        self.pairing = False
        self.window.destroy()
        self.window = None

    def open(self):
        if not self.app.commit():
            return
        if self.window:
            self.window.lift()
            return
        self.active = True
        window = self.window = tk.Toplevel(self.root)
        window.title("Meat Pilot · Device sync")
        window.geometry("750x600")
        window.minsize(520, 420)
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self._dismiss)
        self.title = tk.StringVar(value=self.app.repo.path.name)
        self.detail = tk.StringVar(value="Opening device sync…")
        self.note = tk.StringVar()
        self.address = tk.StringVar()
        self.code = tk.StringVar()
        self.net = tk.StringVar()
        top = ttk.Frame(window, padding=(18, 14, 18, 8))
        top.pack(fill="x")
        ttk.Label(top, textvariable=self.title, font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
        ttk.Label(top, textvariable=self.detail, wraplength=680).pack(anchor="w", pady=5)
        self.tabs = ttk.Notebook(window)
        self.tabs.pack(fill="both", expand=True, padx=16)
        self.files, self.devices, self.conf = [ttk.Frame(self.tabs, padding=12) for _ in range(3)]
        for page, caption in ((self.files,"Workbooks"),(self.devices,"Pair devices"),(self.conf,"Conflicts")):
            self.tabs.add(page, text=caption)
        buttons = ttk.Frame(self.files)
        buttons.pack(fill="x")
        self.share_button = ttk.Button(buttons, text="Share this workbook", command=self.share)
        self.share_button.pack(side="left")
        ttk.Button(buttons, text="Sync now", command=lambda:self.run("sync",{"path":str(self.app.repo.path)},self._update)).pack(side="left",padx=4)
        self.stop_button = ttk.Button(buttons,text="Stop sharing",command=self.stop_sharing)
        self.stop_button.pack(side="left")
        self.local = self._list(self.files,"Shared on this device",3)
        ttk.Button(self.files,text="Open selected local workbook",command=self.open_local).pack(anchor="w")
        self.offers = self._list(self.files,"Available from paired devices",4)
        buttons = ttk.Frame(self.files)
        buttons.pack(fill="x")
        ttk.Button(buttons,text="Find shared workbooks",command=lambda:self.run("available",then=self._available)).pack(side="left")
        ttk.Button(buttons,text="Join selected workbook",command=self.join).pack(side="left",padx=4)
        ttk.Label(self.devices,textvariable=self.net,wraplength=680).pack(anchor="w")
        self.neighbors = self._list(self.devices,"Nearby devices",3)
        buttons = ttk.Frame(self.devices)
        buttons.pack(fill="x")
        ttk.Button(buttons,text="Pair selected device",command=self.invite).pack(side="left")
        ttk.Button(buttons,text="Find by address…",command=self.lookup).pack(side="left",padx=4)
        ttk.Label(self.devices,textvariable=self.code,wraplength=670).pack(anchor="w",pady=(8,3))
        buttons = ttk.Frame(self.devices)
        buttons.pack(fill="x")
        self.approve = ttk.Button(buttons,text="Codes match · Pair",command=self.accept)
        self.approve.pack(side="left")
        self.cancel = ttk.Button(buttons,text="Cancel request",command=self.cancel_pair)
        self.cancel.pack(side="left",padx=4)
        self.paired = self._list(self.devices,"Paired devices",3)
        ttk.Button(self.devices,text="Forget selected device",command=self.forget).pack(anchor="w")
        self.disputes = self._list(self.conf,"Choose a result to keep",4)
        self.disputes.bind("<<TreeviewSelect>>",lambda *_:self._choices())
        self.choices = self._list(self.conf,"Versions of the selected result",4)
        self.choices.bind("<Double-1>", lambda *_:self.view_choice())
        ttk.Button(self.conf,text="Keep selected version",command=self.resolve).pack(anchor="w")
        ttk.Label(window,textvariable=self.note,wraplength=680).pack(anchor="w",padx=18,pady=8)
        self.tabs.bind("<<NotebookTabChanged>>",self._tab)
        self._near({})
        self._update(self.status)
        self.due = 0

    def _list(self, parent, title, height):
        ttk.Label(parent, text=title).pack(anchor="w", pady=(8,2))
        box = ttk.Treeview(parent, show="tree", selectmode="browse", height=height)
        box.column("#0", width=450, minwidth=80)
        box.pack(fill="both", expand=True)
        return box

    @staticmethod
    def _fill(box, rows):
        rows = dict(rows)
        for key in box.get_children():
            if key not in rows:
                box.delete(key)
        for key, text in rows.items():
            if box.exists(key):
                if box.item(key,"text") != text:
                    box.item(key, text=text)
            else:
                box.insert("", "end", iid=key, text=text)

    def _selection(self, box):
        selected = box.selection()
        if not selected:
            self.note.set("Select an item first.")
            return None
        return selected[0]

    def _update(self, status):
        self.status = status or {}
        cur = self.status.get("current")
        if cur and cur["path"] != str(self.app.repo.path):
            cur = None
        if cur:
            count = len(cur["conflicts"])
            pending = cur.get("pending")
            short = f"{count} conflict(s)" if count else ("Awaiting peer" if pending is None else (f"{pending} waiting" if pending else "Shared"))
            detail = f"Last synced: {_time(cur['last_sync'])}  ·  " + ("Waiting for a device to join" if pending is None else f"{pending} changes waiting")
        else:
            short, detail = "", "This workbook is local to this device."
        self.shortcut.configure(text="Device sync" + (" · "+short if short else ""))
        if not self.window:
            return
        self.title.set(self.app.repo.path.name)
        self.detail.set(detail)
        self.share_button.state(["disabled"] if cur else ["!disabled"])
        self.stop_button.state(["!disabled"] if cur else ["disabled"])
        self._fill(self.local,((b["id"], b["name"]) for b in self.status.get("workbooks",[])))
        self._fill(self.paired,((p["peer_id"],p["name"]+"  "+str(p.get("address") or "")) for p in self.status.get("peers",[])))
        self.net.set(f"{self.status.get('name') or 'This computer'}  ·  " + ", ".join(self.status.get("addresses",[])))
        self.conflicts = {c["id"]:c for c in (cur or {}).get("conflicts",[])}
        self._fill(self.disputes,((k,c["label"]) for k,c in self.conflicts.items()))
        self.tabs.tab(self.conf,text=f"Conflicts ({len(self.conflicts)})" if self.conflicts else "Conflicts")
        self._choices()
        errors = list((self.status.get("peer_errors") or {}).values())
        if self.status.get("error"):
            errors.insert(0, self.status["error"])
        if errors:
            self.note.set(str(errors[0]))

    def _tab(self, event=None):
        opened = self.tabs.select() == str(self.devices)
        if opened != self.pairing:
            self.pairing = opened
            self.run("pair_open" if opened else "pair_close",then=self._near)
            self.pair_due = time.monotonic()+1

    def _near(self, data):
        self.nearby = data or {}
        if not self.window:
            return
        self._fill(self.neighbors,((d["peer_id"], d["name"]+"  "+str(d.get("address") or "")) for d in self.nearby.get("devices",[])))
        req = self.nearby.get("request")
        self.approve.state(["!disabled"] if req and req["direction"]=="incoming" and not req["approved"] else ["disabled"])
        self.cancel.state(["!disabled"] if req else ["disabled"])
        self.code.set((f"{req['name']}  ·  Compare code {req['number']} on both devices." if req
                       else self.nearby.get("message") or "Open Pair devices on both devices on the same network."))

    def lookup(self):
        endpoint = simpledialog.askstring("Find by address","Device address or hostname",parent=self.window)
        if endpoint:
            self.run("pair_lookup", {"address":endpoint.strip()}, self._near)

    def invite(self):
        peer = self._selection(self.neighbors)
        if peer:
            self.run("pair_request",{"peer_id":peer},self._near)

    def accept(self):
        req = self.nearby.get("request")
        if req:
            self.run("pair_approve", {"request_id":req["id"]}, self._near)

    def cancel_pair(self):
        req = self.nearby.get("request")
        if req:
            self.run("pair_cancel", {"request_id":req["id"]}, self._near)

    def forget(self):
        peer = self._selection(self.paired)
        if peer and messagebox.askyesno("Forget device","End this pairing? Both devices keep their local workbooks.",parent=self.window):
            self.run("forget",{"peer_id":peer},lambda _:self.refresh("Device forgotten."))

    def refresh(self, message=""):
        if self.window:
            self.note.set(message)
        self.due = 0

    def share(self):
        if self.app.commit():
            self.run("share",{"path":str(self.app.repo.path)},lambda _:self.refresh("Shared. Choose Find shared workbooks on the other device."))

    def stop_sharing(self):
        cur = self.status.get("current")
        if cur and messagebox.askyesno("Stop sharing","Stop exchanging changes for this workbook? Your local file stays here.",parent=self.window):
            self.run("unshare", {"id":cur["id"]},lambda _:self.refresh("Workbook is now local."))

    def _available(self, offers):
        if not self.window:
            return
        self.remote = {i["peer_id"]+"/"+i["id"]:i for i in offers}
        self._fill(self.offers, ((k, i["name"]+"  ·  "+i["peer_name"]) for k,i in self.remote.items()))
        self.note.set("" if offers else "No new shared workbooks found. Open the other app and share its workbook.")

    def open_local(self):
        ident = self._selection(self.local)
        book = next((b for b in self.status.get("workbooks",[]) if b["id"]==ident),None)
        if book and self.app.commit() and self.app.swap(book["path"]):
            self.refresh()

    def join(self):
        key = self._selection(self.offers)
        if key and self.app.commit():
            item = self.remote[key]
            def opened(result):
                if self.app.swap(result["path"]):
                    self.refresh("Joined. Your local copy is ready for offline edits.")
                if self.window and self.offers.exists(key):
                    self.offers.delete(key)
            self.run("join", {"peer_id":item["peer_id"],"id":item["id"]}, opened)

    def _choices(self):
        selection=self.disputes.selection()
        item=self.conflicts.get(selection[0]) if selection else None
        self._fill(self.choices,((c["id"],_result(c["value"])+"  ·  "+("This device" if c.get("local") else str(c["device"])[:12])) for c in (item or {}).get("candidates",[])))

    def view_choice(self):
        key,choice = self._selection(self.disputes),self._selection(self.choices)
        if not key or not choice:
            return
        candidate = next(c for c in self.conflicts[key]["candidates"] if c["id"] == choice)
        win = tk.Toplevel(self.window)
        win.title(self.conflicts[key]["label"])
        detail = tk.Text(win, wrap="word", width=76, height=24)
        detail.pack(fill="both", expand=True)
        detail.insert("1.0", json.dumps(candidate["value"], ensure_ascii=False, indent=2))
        detail.configure(state="disabled")

    def resolve(self):
        cur, key, choice = self.status.get("current"), self._selection(self.disputes), self._selection(self.choices)
        if cur and key and choice:
            self.run("resolve",{"id":cur["id"],"conflict_id":key,"choice":choice},lambda _:self.refresh("Resolution saved."))
