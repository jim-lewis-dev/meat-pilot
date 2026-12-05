#!/usr/bin/env python3
"""Track Meat desktop application. The selected Calc workbook owns all fitness data."""

import argparse
from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk
from zipfile import BadZipFile

import model
from charts import TimePlot, describe
from workbook import Workbook

PAPER, WHITE = "#f4f4ee", "#ffffff"
FOREST, DARK, MUTED = "#163c33", "#162e27", "#52635b"
BORDER, MINT, PALE = "#d4dfd7", "#c5ed88", "#e6efe5"
GREEN, RUST = "#216447", "#a8492d"
DISPLAY, MONO = "DejaVu Sans", "DejaVu Sans Mono"
DASH = "\u2014"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/"fitness-index"/"workspace.json"
DEFAULT = Path.home()/"Documents"/"track_meat.ods"
DATA_ERRORS = (ValueError, OSError, RuntimeError, KeyError, TypeError, BadZipFile)


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def points(value):
    return DASH if value is None else f"{value:,.2f}"


def signed(value):
    return DASH if value is None else f"{value:+,.2f}"


def metric_value(metric, value, units=True):
    if value is None:
        return DASH
    if value == "U":
        return "Unable"
    text = model.format_value(metric, value)
    return f"{text} {metric['unit']}" if units and metric["kind"] != "duration" else text


def load_last():
    try:
        p = Path(json.loads(CONFIG.read_text(encoding="utf-8"))["workbook"])
        if p.is_file():
            return p
    except (ValueError, OSError, KeyError, TypeError):
        pass
    old_default = DEFAULT.with_name("fitness_index.ods")
    if not DEFAULT.exists() and old_default.is_file():
        return old_default
    return DEFAULT


def remember(path):
    try:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        temp = CONFIG.with_name(f".workspace.{os.getpid()}.tmp")
        temp.write_text(json.dumps({"workbook": str(Path(path).resolve())}),encoding="utf-8")
        os.replace(temp,CONFIG)
    except OSError:
        pass


def label(parent, text="", size=10, color=DARK, bg=WHITE, bold=False, **options):
    return tk.Label(
        parent, text=text, bg=bg, fg=color, anchor="w", bd=0, highlightthickness=0,
        font=(DISPLAY, size, "bold" if bold else "normal"), **options
    )


def panel(parent, bg=WHITE):
    return tk.Frame(parent, background=bg, highlightbackground=BORDER, highlightthickness=1)


def action(parent, text, command, primary=False):
    return ttk.Button(parent, text=text, command=command, style="Primary.TButton" if primary else "Action.TButton")


def tree(parent, columns, *, height=6, titles=True):
    """Create an expanding table with a vertical scrollbar."""
    frame = tk.Frame(parent, bg=WHITE)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    names = [key for key, _, _, _ in columns]
    widget = ttk.Treeview(frame, columns=names, show="headings" if titles else "", height=height,
                          selectmode="browse", style="Fit.Treeview")
    for key, name, width, anchor in columns:
        widget.heading(key, text=name, anchor=anchor)
        widget.column(key, width=width, minwidth=min(width, 55), anchor=anchor, stretch=key == names[0])
    bar = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
    widget.configure(yscrollcommand=bar.set)
    widget.grid(row=0, column=0, sticky="nsew")
    bar.grid(row=0, column=1, sticky="ns")
    return frame, widget



def combo(parent,var,items=(),width=23,change=None):
    w=ttk.Combobox(parent,textvariable=var,values=items,state="readonly",width=width)
    if change:
        w.bind("<<ComboboxSelected>>",lambda _:change())
    return w


def textvar(value=""):
    return tk.StringVar(value=value)


def labelled(box,text,row,col=0):
    label(box,text,9,MUTED).grid(row=row,column=col,sticky="w",padx=(0,7))


def table_rows(t,rows):
    t.delete(*t.get_children())
    for key,values in rows:
        t.insert("","end",iid=str(key),values=values)


def group_for(version, mid):
    return next((e for e in version["events"] if mid in e["ids"]),None)


class FitnessApp:
    def __init__(self,root,repo):
        global DISPLAY,MONO
        self.root,self.repo=root,repo
        fonts=set(font.families(root))
        DISPLAY=next((n for n in ("Inter","Work Sans","DejaVu Sans","Arial") if n in fonts),"TkDefaultFont")
        MONO=next((n for n in ("IBM Plex Mono","DejaVu Sans Mono","Menlo") if n in fonts),"TkFixedFont")
        root.title("Track Meat")
        self.icon = None
        icon=Path(__file__).with_name("track-meat.png")
        if icon.exists():
            self.icon=tk.PhotoImage(file=str(icon))
            root.iconphoto(True,self.icon)
        root.configure(bg=PAPER)
        w,h=root.winfo_screenwidth(),root.winfo_screenheight()
        root.geometry(f"{min(w,1400)}x{min(h,910)}+0+0")
        root.minsize(min(w,900),min(h,660))
        try: root.attributes("-zoomed",True)
        except tk.TclError: pass
        self.style=ttk.Style(root)
        self.configure_styles()
        self.page=""
        self.pages={}
        self.nav={}
        self.mid=None
        self.original=None
        self.dirty=False
        self.busy=False
        self.timeline_cache={}
        self.limit_stamp=textvar()
        self.cutoff=None
        self.version_name=textvar()
        self.search=textvar()
        self.fields={k:textvar() for k in ("timestamp","value","body_weight","assistance","notes")}
        self.chart_mode=textvar("Body score")
        self.chart_target=textvar()
        self.compare=textvar("None")
        self.window=textvar("All history")
        self.from_stamp=textvar()
        self.change_preset="last"
        self.through_stamp=textvar()
        self.poll_job=None
        self._layout()
        from peer_desktop import DesktopSync
        self.device_sync = DesktopSync(self, self.sync_button)
        self._overview()
        self._log()
        self._analytics()
        self._changes()
        self._what_if()
        self._models()
        self._load_data()
        self.page_to("Scorecard")
        self.status(f"Workbook  {self.repo.path}")
        root.bind("<Control-s>", self.key_save)
        root.bind("<F11>", lambda _: self.toggle_fullscreen())
        root.bind("<Escape>",lambda _: root.attributes("-fullscreen",False))
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.poll_job=root.after(1800,self.poll)

    def configure_styles(self):
        s = self.style
        s.theme_use("clam")
        s.configure(".", font=(DISPLAY, 10))
        common = {"borderwidth": 1, "padding": (11, 6), "background": WHITE, "foreground": DARK,
                  "bordercolor": BORDER, "lightcolor": WHITE, "darkcolor": WHITE, "relief": "flat"}
        s.configure("Action.TButton", **common)
        s.map("Action.TButton", background=[("active", PALE)])
        s.configure("Primary.TButton", background=FOREST, foreground=WHITE, bordercolor=FOREST,
                    lightcolor=FOREST, darkcolor=FOREST, padding=(13, 7), borderwidth=1,
                    font=(DISPLAY, 10, "bold"))
        s.map("Primary.TButton", background=[("active", GREEN)], foreground=[("active", WHITE)])
        s.configure("Fit.Treeview", background=WHITE, fieldbackground=WHITE, foreground=DARK,
                    font=(DISPLAY, 10), rowheight=27, borderwidth=0, relief="flat")
        s.map("Fit.Treeview", background=[("selected", PALE)], foreground=[("selected", FOREST)])
        s.configure("Fit.Treeview.Heading", font=(DISPLAY, 9, "bold"), foreground=MUTED,
                    background="#edf0ea", relief="flat", padding=(4, 5))
        s.configure("TEntry", padding=(6, 5), fieldbackground=WHITE)
        s.configure("TCombobox", padding=(6, 4), fieldbackground=WHITE)
        s.map("TCombobox", fieldbackground=[("readonly", WHITE)])
        self.root.option_add("*tearOff", False)


    def _layout(self):
        root=self.root
        root.columnconfigure(0,weight=1);root.rowconfigure(2,weight=1)
        top=tk.Frame(root,bg=WHITE,padx=20,pady=9);top.grid(row=0,column=0,sticky="ew")
        top.columnconfigure(2,weight=1)
        brand=tk.Frame(top,bg=WHITE);brand.grid(row=0,column=0,padx=(0,20))
        if self.icon:
            self.header_icon = self.icon.subsample(max(1, round(self.icon.width() / 28)))
            tk.Label(brand, image=self.header_icon, bg=WHITE, borderwidth=0).pack(side="left", padx=(0, 8))
        label(brand,"Track Meat",16,FOREST,bold=True).pack(side="left")
        bar=tk.Frame(top,bg=WHITE);bar.grid(row=0,column=1,sticky="w")
        for name in ("Scorecard","Test log","Trends","Changes","What if?","Models"):
            b=tk.Button(bar,text=name,command=lambda n=name:self.page_to(n),font=(DISPLAY,10,"bold"),relief="flat",
                        bd=0,highlightthickness=0,padx=11,pady=7,activebackground=PALE,cursor="hand2")
            b.pack(side="left",padx=1);self.nav[name]=b
        file_button=tk.Menubutton(top,text="File \u25be",font=(DISPLAY,10),bg=WHITE,fg=DARK,relief="flat",
                                  cursor="hand2",highlightbackground=BORDER,highlightthickness=1,padx=9,pady=6)
        file_button.grid(row=0,column=3,sticky="e")
        menu=tk.Menu(file_button,tearoff=False)
        for name,cmd in (("Open workbook...",self.open_file),("New workbook...",self.new_file),
                         ("Open this workbook in Calc",self.open_calc),("Reload workbook",self.reload_file),
                         ("Migrate previous log...",self.migrate)):
            menu.add_command(label=name,command=cmd)
        menu.add_command(label="Device sync...",command=lambda:self.device_sync.open())
        menu.add_separator()
        menu.add_command(label="Full screen   F11",command=self.toggle_fullscreen)
        menu.add_command(label="Quit",command=self.close);file_button["menu"]=menu
        ctx=tk.Frame(root,bg=PAPER,padx=20,pady=5);ctx.grid(row=1,column=0,sticky="ew")
        label(ctx,"Scoring model",9,MUTED,PAPER).pack(side="left",padx=(0,7))
        self.picker=combo(ctx,self.version_name,width=26,change=self.choose_version);self.picker.pack(side="left")
        self.book_name=label(ctx,size=9,color=MUTED,bg=PAPER);self.book_name.pack(side="left",padx=12)
        action(ctx,"Latest",self.latest).pack(side="right")
        self.sync_button=ttk.Button(ctx,text="Device sync")
        self.sync_button.pack(side="left",padx=4)
        self.cutbox=ttk.Entry(ctx,textvariable=self.limit_stamp,width=21)
        self.cutbox.pack(side="right",padx=6)
        self.cutbox.bind("<Return>",lambda _: self.apply_cutoff())
        self.cutbox.bind("<FocusOut>",lambda _:self.apply_cutoff())
        label(ctx,"As of",9,MUTED,PAPER).pack(side="right")
        self.content=tk.Frame(root,bg=PAPER);self.content.grid(row=2,column=0,sticky="nsew")
        self.content.columnconfigure(0,weight=1);self.content.rowconfigure(0,weight=1)
        self.footer=label(root,size=9,color=MUTED,bg=PAPER,padx=21,pady=4)
        self.footer.grid(row=3,column=0,sticky="ew")

    def _new_page(self,name):
        p=tk.Frame(self.content,bg=PAPER,padx=20,pady=8)
        self.pages[name]=p
        p.columnconfigure(0,weight=1)
        return p

    def status(self,text,error=False):
        self.footer.configure(text=text,fg=RUST if error else MUTED)

    def toggle_fullscreen(self):
        self.root.attributes("-fullscreen",not bool(self.root.attributes("-fullscreen")))
        return "break"

    def _load_data(self):
        self.catalog=list(self.repo.catalog)
        self.metrics={m["id"]:m for m in self.catalog}
        self.versions={v["id"]:v for v in self.repo.models}
        self.graders={vid:model.grader(self.catalog,v) for vid,v in self.versions.items()}
        self.cutoff=self.repo.cutoff
        self.limit_stamp.set(self.cutoff or "")
        self.names={v["id"]:f"{v['name']} [{v['id']}]" for v in self.repo.models}
        self.by_name={n:i for i,n in self.names.items()}
        self.version=self.versions[self.repo.selected_model]
        self.version_name.set(self.names[self.version["id"]])
        self.picker["values"]=list(self.names.values())
        self.book_name.configure(text=self.repo.path.name)
        self.root.title(f"Track Meat  |  {self.repo.path.name}")
        if self.mid not in self.metrics:
            self.mid=next(iter(self.metrics),None)
        self.timeline_cache.clear()
        self._snapshot()

    def _snapshot(self):
        self.snap=model.snapshot(self.catalog,self.version,self.repo.observations,self.cutoff)

    def observations(self):
        return [r for r in self.repo.observations if r["timestamp"] <= (self.cutoff or now())]

    def timeline(self,version):
        key=(version["id"],self.cutoff)
        if key not in self.timeline_cache:
            self.timeline_cache[key]=model.timeline(self.catalog,version,self.repo.observations,self.cutoff)
        return self.timeline_cache[key]

    def apply_cutoff(self):
        raw=self.limit_stamp.get().strip()
        try: value=model.normalize_timestamp(raw) if raw else None
        except ValueError as exc:
            self.status(str(exc),True);return False
        if value!=self.cutoff:
            if not self.commit():return False
            try:self.repo.set_cutoff(value)
            except DATA_ERRORS as exc:
                self.status(str(exc),True);return False
            self.cutoff=value
            self.from_stamp.set("");self.through_stamp.set("")
            self.limit_stamp.set(value or "")
            self._snapshot();self.render()
        return True

    def latest(self):
        self.limit_stamp.set("");self.apply_cutoff()

    def choose_version(self):
        if not self.commit():
            self.version_name.set(self.names[self.version["id"]]);return
        chosen=self.by_name.get(self.version_name.get())
        if chosen and chosen!=self.version["id"]:
            try:self.repo.select_model(chosen)
            except DATA_ERRORS as exc:
                self.status(str(exc),True);self.version_name.set(self.names[self.version["id"]]);return
            self._load_data();self.render()

    def page_to(self,name):
        if self.page==name:return
        if not self.commit(): return
        if self.page:self.pages[self.page].grid_remove()
        self.page=name
        self.pages[name].grid(row=0,column=0,sticky="nsew")
        for key,b in self.nav.items():b.configure(bg=FOREST if key==name else WHITE,fg=WHITE if key==name else MUTED)
        self._snapshot();self.render()

    def render(self):
        if self.page=="Scorecard":self.draw_overview()
        elif self.page=="Test log":self.draw_log()
        elif self.page=="Trends":self.draw_trends()
        elif self.page=="Changes":self.draw_changes()
        elif self.page=="What if?":self.draw_projection()
        elif self.page=="Models":self.draw_models()

    def poll(self):
        try:
            if not self.dirty and not self.busy and self.repo.refresh_if_changed():
                self._load_data();self.render();self.status("Workbook refreshed.")
        except DATA_ERRORS as exc:
            self.status(f"Workbook refresh: {exc}",True)
        finally:
            self.poll_job=self.root.after(2200,self.poll)

    def swap(self,filename):
        try: book=Workbook(Path(filename))
        except DATA_ERRORS as exc:
            self.status(str(exc),True);return False
        self.repo=book;self.cutoff=None;self.limit_stamp.set("")
        self.from_stamp.set("");self.through_stamp.set("");self.change_preset="last";self.original=None
        self._load_data();self.render();remember(self.repo.path)
        self.status(f"Opened {self.repo.path}")
        return True

    def open_file(self):
        if not self.commit():return
        p=filedialog.askopenfilename(parent=self.root,filetypes=[("Calc workbooks","*.ods")])
        if p:self.swap(p)

    def new_file(self):
        if not self.commit():return
        p=filedialog.asksaveasfilename(parent=self.root,defaultextension=".ods",filetypes=[("Calc workbooks","*.ods")],initialfile="track_meat_training.ods")
        if not p:return
        if Path(p).exists():
            self.status("Choose an unused filename for a new workbook.",True);return
        self.swap(p)

    def reload_file(self):
        if not self.commit():return
        try:self.repo.reload();self._load_data();self.render();self.status("Workbook refreshed.")
        except DATA_ERRORS as exc:self.status(str(exc),True)

    def open_calc(self):
        if not self.commit():return
        try:
            from live_calc import open_in_calc
            open_in_calc(self.repo.path)
        except DATA_ERRORS as exc:self.status(str(exc),True)

    def migrate(self):
        if not self.commit():return
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        old_database = data_home / "fitness-index" / "fitness.sqlite3"
        location = {"initialdir": str(old_database.parent), "initialfile": old_database.name} if old_database.is_file() else {}
        p = filedialog.askopenfilename(parent=self.root, title="Choose a previous fitness log",
            filetypes=[("Previous fitness logs", "*.ods *.xlsx *.sqlite3 *.sqlite *.db"), ("All files", "*")], **location)
        if not p:return
        dest = filedialog.asksaveasfilename(parent=self.root, title="Save the imported training log",
            defaultextension=".ods", initialdir=str(DEFAULT.parent), initialfile="track_meat_training.ods",
            filetypes=[("Calc workbooks", "*.ods")])
        if not dest:return
        try:
            from migrate import migrate_legacy
            n=migrate_legacy(p,dest)
            if self.swap(dest):self.status(f"Migrated {n} observations.")
        except DATA_ERRORS as exc:self.status(str(exc),True)

    def close(self):
        if not self.commit() and not messagebox.askyesno("Unsaved result","Discard the unsaved edit and close?",parent=self.root,default="no"):
            return
        if self.poll_job:self.root.after_cancel(self.poll_job)
        self.device_sync.close()
        self.root.destroy()

    def commit(self):
        return self.save_result(redraw=False) if self.dirty and self.page=="Test log" else True

    def key_save(self,event=None):
        if self.page=="Test log":self.save_result()
        return "break"

    def _overview(self):
        p=self._new_page("Scorecard");p.columnconfigure(0,weight=3,uniform="ov");p.columnconfigure(1,weight=2,uniform="ov");p.rowconfigure(1,weight=1)
        top=tk.Frame(p,bg=FOREST,padx=20,pady=12);top.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,10))
        top.columnconfigure(2,weight=1)
        self.hero=label(top,"Body score",11,WHITE,FOREST,True);self.hero.grid(row=0,column=0,sticky="w")
        self.body_number=label(top,size=37,color=MINT,bg=FOREST,bold=True);self.body_number.grid(row=1,column=0,sticky="w",padx=(0,20))
        self.coverage=label(top,size=9,color="#d6e5da",bg=FOREST);self.coverage.grid(row=2,column=0,sticky="w")
        self.orient=label(top,size=12,color=WHITE,bg=FOREST,bold=True,justify="left");self.orient.grid(row=0,column=1,rowspan=3,padx=15,sticky="w")
        self.chart_title=label(top,"Score history",10,WHITE,FOREST,True);self.chart_title.grid(row=0,column=2,sticky="w",padx=10)
        self.hero_plot=TimePlot(top,height=72,dark=True);self.hero_plot.grid(row=1,column=2,rowspan=2,sticky="nsew",padx=(8,0))
        left=panel(p);left.grid(row=1,column=0,sticky="nsew",padx=(0,5));left.columnconfigure(0,weight=1);left.rowconfigure(1,weight=1);left.rowconfigure(3,weight=1)
        label(left,"Category scores",15,bold=True).grid(row=0,column=0,sticky="w",padx=13,pady=(9,3))
        f,self.groups_tree=tree(left,[("name","Category",212,"w"),("weight","Weight",62,"e"),("coverage","Tests",50,"e"),("l","Left",62,"e"),("r","Right",62,"e"),("value","Combined",84,"e")],height=5)
        f.grid(row=1,column=0,sticky="nsew",padx=7,pady=4)
        self.groups_tree.bind("<Double-1>",self.inspect_group);self.groups_tree.bind("<Return>",self.inspect_group)
        label(left,"Side-to-side grades",13,bold=True).grid(row=2,column=0,sticky="w",padx=13,pady=(8,2))
        f,self.pairs=tree(left,[("name","Test",200,"w"),("l","Left",79,"e"),("r","Right",79,"e"),("p","Combined",88,"e")],height=4)
        f.grid(row=3,column=0,sticky="nsew",padx=7,pady=(2,7));self.pairs.bind("<Double-1>",self.open_weaker)
        right=panel(p);right.grid(row=1,column=1,sticky="nsew",padx=(5,0));right.columnconfigure(0,weight=1);right.rowconfigure(2,weight=1)
        rb=tk.Frame(right,bg=WHITE);rb.grid(row=0,column=0,sticky="ew",padx=13,pady=9)
        label(rb,"Recent results",15,bold=True).pack(side="left")
        action(rb,"Log a result",lambda:self.page_to("Test log"),True).pack(side="right")
        self.overview_text=label(right,size=9,color=MUTED,wraplength=340,justify="left");self.overview_text.grid(row=1,column=0,sticky="w",padx=13,pady=(0,5))
        f,self.recent=tree(right,[("test","Measurement",183,"w"),("raw","Result",75,"e"),("grade","Grade",77,"e")],height=6)
        f.grid(row=2,column=0,sticky="nsew",padx=7,pady=3);self.recent.bind("<Double-1>",self.open_recent)
        action(right,"Explain the score change",lambda:self.page_to("Changes")).grid(row=3,column=0,sticky="w",padx=12,pady=8)

    def draw_overview(self):
        s=self.snap
        self.body_number.configure(text=points(s["overall"]))
        self.coverage.configure(text=f'{s["count"]} / {s["total"]} measurements recorded')
        self.orient.configure(text=f'Left     {points(s["left"])}\nRight   {points(s["right"])}')
        hist=self.timeline(self.version)
        self.hero_plot.set([(self.version["name"],[(r["timestamp"],r["overall"]) for r in hist])],
                           empty="Your first recorded test starts the score history.",steps=True)
        scores=[r["overall"] for r in hist if r["overall"] is not None]
        self.chart_title.configure(text="Score history"+(f"    Best  {points(max(scores))}" if scores else ""))
        table_rows(self.groups_tree,[(k,(k,f'{v["weight"]/sum(g["weight"] for g in s["groups"].values()):.1%}',f'{v["count"]}/{v["total"]}',points(v["left"]),points(v["right"]),points(v["combined"]))) for k,v in s["groups"].items()])
        self.pair_events=[e for e in self.version["events"] if len(e["ids"])==2]
        table_rows(self.pairs,[(i,(e["name"],*(points(s["events"][e["name"]][axis]) for axis in ("left","right","combined")))) for i,e in enumerate(self.pair_events)])
        self.recent_items=sorted(self.observations(),key=lambda r:r["timestamp"],reverse=True)[:40]
        rows=[]
        for i,r in enumerate(self.recent_items):
            m=self.metrics[r["id"]]
            rows.append((i,(m["name"],metric_value(m,r["value"]),points(self.grade(self.version,r)))))
        table_rows(self.recent,rows)
        self.overview_text.configure(text=(f'Oldest input in this score: {s["oldest"]}' if s.get("oldest") else "Record any test to see its contribution."))

    def inspect_group(self,_=None):
        keys=self.groups_tree.selection()
        if keys:
            self.chart_mode.set("Category");self.chart_target.set(keys[0]);self.page_to("Trends")

    def open_recent(self,_=None):
        keys=self.recent.selection()
        if keys:self.open_record(self.recent_items[int(keys[0])])

    def open_weaker(self,_=None):
        keys=self.pairs.selection()
        if not keys:return
        e=self.pair_events[int(keys[0])];res=self.snap["events"][e["name"]]
        self.pick_test(e["ids"][0] if (res["left"] or 0)<=(res["right"] or 0) else e["ids"][1])

    def _log(self):
        p=self._new_page("Test log");p.columnconfigure(0,weight=2,uniform="log");p.columnconfigure(1,weight=3,uniform="log");p.rowconfigure(0,weight=1)
        side=panel(p);side.grid(row=0,column=0,sticky="nsew",padx=(0,5));side.columnconfigure(0,weight=1);side.rowconfigure(2,weight=1)
        row=tk.Frame(side,bg=WHITE);row.grid(row=0,column=0,sticky="ew",padx=12,pady=10)
        label(row,"Measurements",15,bold=True).pack(side="left")
        action(row,"Add test",self.add_test).pack(side="right")
        search=tk.Frame(side,bg=WHITE);search.grid(row=1,column=0,sticky="ew",padx=12,pady=(0,8))
        label(search,"Find",9,MUTED).pack(side="left",padx=(0,7))
        ttk.Entry(search,textvariable=self.search).pack(side="left",expand=True,fill="x")
        self.search.trace_add("write",lambda *_:self.filter_tests())
        heading_font = font.Font(font=self.style.lookup("Fit.Treeview.Heading", "font"))
        result_width = heading_font.measure("Latest Result") + 22
        score_width = heading_font.measure("Latest Score") + 22
        f, self.test_list = tree(side, [
            ("name", "Test", 165, "w"),
            ("latest", "Latest Result", result_width, "e"),
            ("score", "Latest Score", score_width, "e")
        ])
        self.test_list.column("latest", minwidth=result_width)
        self.test_list.column("score", minwidth=score_width)
        p.columnconfigure(0, minsize=result_width + score_width + 100)
        f.grid(row=2,column=0,sticky="nsew",padx=7,pady=(0,7));self.test_list.bind("<<TreeviewSelect>>",self.select_test)
        editor=panel(p);editor.grid(row=0,column=1,sticky="nsew",padx=(5,0))
        editor.columnconfigure(0,weight=1);editor.rowconfigure(8,weight=1)
        self.metric_title=label(editor,size=16,bold=True);self.metric_title.grid(row=0,column=0,sticky="w",padx=13,pady=(10,0))
        self.context=label(editor,size=9,color=MUTED);self.context.grid(row=1,column=0,sticky="w",padx=13)
        form=tk.Frame(editor,bg=WHITE);form.grid(row=2,column=0,sticky="ew",padx=13,pady=6);form.columnconfigure(4,weight=1)
        labelled(form,"Date/Time",0,0)
        self.result_unit=label(form,size=9,color=MUTED);self.result_unit.grid(row=0,column=1,sticky="w")
        self.time_field=ttk.Entry(form,width=20,textvariable=self.fields["timestamp"]);self.time_field.grid(row=1,column=0,sticky="w",padx=(0,5))
        self.value_field=ttk.Entry(form,width=11,textvariable=self.fields["value"]);self.value_field.grid(row=1,column=1,sticky="w")
        action(form,"Save",self.save_result,True).grid(row=1,column=2,padx=(4,2))
        action(form,"New",self.new_record).grid(row=1,column=3,padx=2)
        self.delete_button=action(form,"Delete",self.delete_record);self.delete_button.grid(row=1,column=4,sticky="w",padx=2)
        self.assist_box=tk.Frame(editor,bg=WHITE);self.assist_box.grid(row=3,column=0,sticky="w",padx=13)
        for j,(k,t) in enumerate([("body_weight","Body weight (lb)"),("assistance","Six-rep assistance (lb)")]):
            label(self.assist_box,t,9,MUTED).grid(row=0,column=j*2,sticky="w")
            ttk.Entry(self.assist_box,textvariable=self.fields[k],width=8).grid(row=0,column=j*2+1,padx=(3,8),pady=2)
        notes=tk.Frame(editor,bg=WHITE);notes.grid(row=4,column=0,sticky="ew",padx=13,pady=(2,5))
        label(notes,"Notes",9,MUTED).pack(side="left",padx=(0,5))
        ttk.Entry(notes,textvariable=self.fields["notes"]).pack(side="left",fill="x",expand=True)
        self.edit_state=label(editor,size=9,color=MUTED,wraplength=600,justify="left");self.edit_state.grid(row=5,column=0,sticky="w",padx=13)
        self.test_state=label(editor,size=11,color=FOREST,bg=PALE,bold=True,padx=8,pady=6,justify="left")
        self.test_state.grid(row=6,column=0,sticky="ew",padx=13,pady=5)
        self.protocol=label(editor,size=10,color=MUTED,wraplength=500,justify="left")
        self.protocol.grid(row=7,column=0,sticky="ew",padx=13,pady=(1,5))
        editor.bind("<Configure>",lambda e:self.protocol.configure(wraplength=max(220,e.width-30)))
        f,self.test_history=tree(editor,[("t","Date/Time",144,"w"),("r","Result",69,"e"),("g","Grade",69,"e"),("n","Notes",120,"w")],height=3)
        f.grid(row=8,column=0,sticky="nsew",padx=8,pady=3)
        self.test_history.bind("<Double-1>",self.edit_history);self.test_history.bind("<Return>",self.edit_history)
        for k,w in (("timestamp",self.time_field),("value",self.value_field)):
            w.bind("<Return>",self.key_save)
        for v in self.fields.values():v.trace_add("write",self.mark_dirty)

    def visible_tests(self):
        term=self.search.get().strip().casefold()
        return [m for m in self.catalog if term in m["name"].casefold()]

    def filter_tests(self):
        if self.page!="Test log" or self.busy:return
        if self.commit():self.draw_log()

    def draw_log(self,record=None):
        tests=self.visible_tests()
        latest={r["id"]:r for r in sorted(self.observations(),key=lambda r:r["timestamp"])}
        self.busy=True
        rows = []
        for metric in tests:
            current = latest.get(metric["id"])
            result = metric_value(metric, current["value"]) if current else ""
            score = points(self.grade(self.version, current)) if current else ""
            rows.append((metric["id"], (metric["name"], result, score)))
        table_rows(self.test_list, rows)
        if self.mid not in [m["id"] for m in tests]:self.mid=tests[0]["id"] if tests else None
        if self.mid is not None:
            self.test_list.selection_set(str(self.mid));self.test_list.see(str(self.mid))
        self.busy=False
        self.load_editor(record)

    def pick_test(self,mid):
        if not self.commit():return False
        self.busy=True;self.search.set("");self.busy=False;self.mid=mid
        if self.page!="Test log":self.page_to("Test log")
        else:self.draw_log()
        self.value_field.focus_set()
        return True

    def select_test(self,_=None):
        selection=self.test_list.selection()
        if self.busy or self.page!="Test log" or not selection:return
        mid=int(selection[0])
        if self.mid==mid:return
        if not self.commit():
            if self.mid is not None:self.test_list.selection_set(str(self.mid))
            return
        self.mid=mid;self.load_editor()

    def grade(self,version,r):
        return self.graders[version["id"]](r)

    def load_editor(self,record=None):
        self.busy=True;self.dirty=False;self.original=record.copy() if record else None
        try:
            stamp=(record or {}).get("timestamp") or self.cutoff or now()
            self.fields["timestamp"].set(stamp)
            for k in ("value","body_weight","assistance","notes"):
                value=(record or {}).get(k,"")
                if k=="value" and record:value=model.format_value(self.metrics[self.mid],value)
                if k in ("body_weight","assistance") and isinstance(value,(int,float)):value=f"{value:g}"
                self.fields[k].set("" if value is None else str(value))
            m=self.metrics.get(self.mid)
            self.delete_button.state(["!disabled"] if record else ["disabled"])
            self.show_assist()
            if not m:
                self.metric_title.configure(text="No matching test");self.context.configure(text="");self.result_unit.configure(text="Result")
                self.test_state.configure(text="");self.protocol.configure(text="");self.edit_state.configure(text="")
                table_rows(self.test_history,[]);return
            e=group_for(self.version,self.mid);self.metric_title.configure(text=m["name"])
            self.context.configure(text=(e["group"] if e else "Recorded outside the selected model")+f"   /   Test ID {self.mid}")
            self.result_unit.configure(text=f'Result ({m["unit"]})')
            hint="  A seven-minute duration is 7:00." if m["kind"]=="duration" else ""
            self.edit_state.configure(text=("Editing saved result." if record else "New result.")+" U = attempted and unable."+hint,fg=MUTED)
            history=sorted((r for r in self.observations() if r["id"]==self.mid),key=lambda r:r["timestamp"],reverse=True)
            self.log_history_rows=history
            current=history[0] if history else None
            valid=[r for r in history if r["value"]!="U"]
            best=(min if m["direction"]=="lower" else max)(valid,key=lambda r:r["value"]) if valid else None
            grade=self.grade(self.version,current) if current else None
            text=f'Latest  {metric_value(m,current["value"]) if current else DASH}      Grade  {points(grade)}      Best to date  {metric_value(m,best["value"]) if best else DASH}'
            if e and len(e["ids"])==2:
                pair=self.snap["events"][e["name"]]
                text+=f'\nLeft  {points(pair["left"])}      Right  {points(pair["right"])}      Combined  {points(pair["combined"])}'
            self.test_state.configure(text=text)
            self.protocol.configure(text=m["protocol"])
            table_rows(self.test_history,[(i,(r["timestamp"],metric_value(m,r["value"]),points(self.grade(self.version,r)),r.get("notes") or "")) for i,r in enumerate(history)])
        finally:self.busy=False

    def show_assist(self):
        m=self.metrics.get(self.mid) if hasattr(self,"metrics") else None
        supports=m is not None and any((group_for(v,self.mid) or {}).get("assist") for v in self.versions.values())
        if supports and self.fields["value"].get().strip() in ("0","0.0"):self.assist_box.grid();return True
        self.assist_box.grid_remove();return False

    def mark_dirty(self,*_):
        if self.busy or self.page!="Test log":return
        self.dirty=True;self.show_assist();self.edit_state.configure(text="Unsaved entry",fg=RUST)

    def save_result(self,redraw=True):
        if self.mid is None:return True
        value=self.fields["value"].get().strip()
        if not value and self.original is None and not self.fields["notes"].get().strip():
            self.dirty=False;return True
        try:
            metric=self.metrics[self.mid];raw=model.parse_value(metric,value)
            if raw is None:raise ValueError("Enter a result or U. Use Delete to remove a saved observation.")
            stamp=model.normalize_timestamp(self.fields["timestamp"].get())
            rec={"id":self.mid,"timestamp":stamp,"value":raw,"notes":self.fields["notes"].get().strip()}
            if self.show_assist():
                for k in ("body_weight","assistance"):
                    val=self.fields[k].get().strip();rec[k]=float(val) if val else None
            old=self.original
            if not old and any(r["timestamp"]==stamp and r["id"]==self.mid for r in self.repo.observations):
                raise ValueError("A result already exists for this test at this time. Edit it from the history or enter a different time.")
            self.repo.save_observation(rec,original=old)
        except DATA_ERRORS as exc:
            self.status(str(exc),True);self.edit_state.configure(text="Check entry",fg=RUST);return False
        self.dirty=False;self.original=rec.copy()
        self._load_data()
        if redraw:self.draw_log(rec)
        self.status(f'Saved {metric["name"]} at {stamp}.'+("   Gravy town." if (self.grade(self.version,rec) or 0)>1000 else ""))
        return True

    def new_record(self):
        if self.commit():self.load_editor();self.value_field.focus_set()

    def edit_history(self,_=None):
        keys=self.test_history.selection()
        if keys and self.commit():
            self.load_editor(self.log_history_rows[int(keys[0])]);self.value_field.focus_set();self.value_field.selection_range(0,"end")

    def open_record(self,rec):
        if self.pick_test(rec["id"]):self.load_editor(rec)

    def delete_record(self):
        if not self.original:return
        rec=self.original
        if not messagebox.askyesno("Delete observation",f'Delete {self.metrics[self.mid]["name"]} at {rec["timestamp"]}?',parent=self.root,default="no"):return
        try:self.repo.delete_observation(rec)
        except DATA_ERRORS as exc:self.status(str(exc),True);return
        self.dirty=False;self.original=None;self._load_data();self.draw_log();self.status("Observation deleted.")

    def _analytics(self):
        p=self._new_page("Trends");p.rowconfigure(2,weight=3);p.rowconfigure(3,weight=2)
        tools=tk.Frame(p,bg=PAPER);tools.grid(row=0,column=0,sticky="ew",pady=(0,6))
        self.mode_box=combo(tools,self.chart_mode,["Body score","Category","Test grade","Raw test result"],15,self.draw_trends)
        self.mode_box.pack(side="left")
        self.target_box=combo(tools,self.chart_target,width=36,change=self.draw_trends);self.target_box.pack(side="left",padx=5)
        label(tools,"Compare",9,MUTED,PAPER).pack(side="left",padx=(7,3))
        self.overlay=combo(tools,self.compare,width=24,change=self.draw_trends);self.overlay.pack(side="left")
        self.range_box=combo(tools,self.window,["All history","30 days","90 days","365 days"],11,self.draw_trends);self.range_box.pack(side="right")
        caption=tk.Frame(p,bg=WHITE,padx=14,pady=8);caption.grid(row=1,column=0,sticky="ew")
        self.series_title=label(caption,size=16,bold=True);self.series_title.pack(side="left")
        self.series_legend=label(caption,size=10,color=MUTED);self.series_legend.pack(side="right")
        self.large_plot=TimePlot(p,height=230);self.large_plot.grid(row=2,column=0,sticky="nsew")
        lower=panel(p);lower.grid(row=3,column=0,sticky="nsew",pady=(8,0));lower.columnconfigure(0,weight=1);lower.rowconfigure(2,weight=1)
        self.summary_note=label(lower,size=10,color=MUTED);self.summary_note.grid(row=0,column=0,sticky="w",padx=12,pady=6)
        self.summary_nums=label(lower,size=12,color=FOREST,bold=True,wraplength=1080,justify="left");self.summary_nums.grid(row=1,column=0,sticky="ew",padx=12,pady=(0,4))
        lower.bind("<Configure>",lambda e:self.summary_nums.configure(wraplength=max(300,e.width-28)))
        f,self.samples=tree(lower,[("t","Date/Time",175,"w"),("v","Primary",145,"e"),("cmp","Comparison",145,"e"),("delta","Difference",118,"e")],height=5)
        f.grid(row=2,column=0,sticky="nsew",padx=7,pady=(0,6))

    def _series(self,version,mode,target,cutoff):
        rows=[r for r in self.observations() if not cutoff or r["timestamp"]>=cutoff]
        if mode.startswith("Test") or mode=="Raw test result":
            mid=next((m["id"] for m in self.catalog if m["name"]==target),None)
            if mid is None:return []
            if mode=="Test grade" and not group_for(version,mid):return []
            return sorted([(r["timestamp"],None if r["value"]=="U" else r["value"]) if mode=="Raw test result"
                           else (r["timestamp"],self.grade(version,r)) for r in rows if r["id"]==mid])
        timeline=self.timeline(version)
        if mode=="Category":
            ids={i for e in version["events"] if e["group"]==target for i in e["ids"]}
            stamps={r["timestamp"] for r in rows if r["id"] in ids}
            return [(r["timestamp"],r["groups"][target]) for r in timeline if r["timestamp"] in stamps]
        return [(r["timestamp"],r["overall"]) for r in timeline if not cutoff or r["timestamp"]>=cutoff]

    def draw_trends(self):
        mode=self.chart_mode.get()
        choices=[g["name"] for g in self.version["groups"]] if mode=="Category" else [m["name"] for m in self.catalog]
        if mode=="Body score":
            self.chart_target.set("Whole body");self.target_box.configure(values=["Whole body"],state="disabled")
        else:
            self.target_box.configure(values=choices,state="readonly")
            if self.chart_target.get() not in choices:self.chart_target.set(choices[0] if choices else "")
        other_names=["None"]+[n for i,n in self.names.items() if i!=self.version["id"]]
        self.overlay.configure(values=other_names,state="disabled" if mode=="Raw test result" else "readonly")
        if self.compare.get() not in other_names or mode=="Raw test result":self.compare.set("None")
        target=self.chart_target.get()
        cutoff=None
        if self.window.get()!="All history":
            cutoff=(datetime.fromisoformat(self.cutoff or now())-timedelta(days=int(self.window.get().split()[0]))).strftime("%Y-%m-%d %H:%M:%S")
        primary=self._series(self.version,mode,target,cutoff)
        other=self.versions.get(self.by_name.get(self.compare.get()))
        comp=self._series(other,mode,target,cutoff) if other else []
        metric=next((m for m in self.catalog if m["name"]==target),None)
        raw=mode=="Raw test result" and metric
        unit="points" if not raw else ("seconds" if raw["kind"]=="duration" else raw["unit"])
        fmt=lambda x: f"{x:,.2f}"
        if raw and raw["kind"]=="duration":
            fmt=lambda x:metric_value(raw,round(max(0,x),2),False)
        series=[(self.version["name"] if not raw else target,primary)]
        if other:series.append((other["name"],comp))
        self.series_title.configure(text=target+(" (raw)" if raw else ""))
        self.series_legend.configure(text=("" if raw else self.version["name"])+("   /   "+other["name"]+" (dashed)" if other else ""))
        self.large_plot.set(series,empty="No observations in this range for the selected measurement and model.",formatter=fmt,steps=mode in ("Category","Body score"))
        stats=describe([v for _,v in primary],bool(raw and raw["direction"]=="lower"))
        distinct_note="Population of recorded test results" if mode in ("Test grade","Raw test result") else "Scores at contributing observation times"
        note=distinct_note
        if other and not comp:note+=". The comparison model has no matching history or category."
        self.summary_note.configure(text=note)
        if stats:
            self.summary_nums.configure(text=(
                f'{stats["count"]} values     Mean {fmt(stats["mean"])}     Min {fmt(stats["min"])}     Max {fmt(stats["max"])}'
                f'     Sample variance {points(stats["variance"])} {unit}\u00b2\n'
                f'Change {signed(stats["change"])} {unit}     From best {points(stats["off_best"])} {unit}'
                f'     Improvement streak {stats["streak"]}     Longest {stats["longest"]}'))
        else:self.summary_nums.configure(text="No graded or numeric results in this view.")
        a=dict(primary);b=dict(comp);stamps=sorted(set(a)|set(b),reverse=True)
        table_rows(self.samples,[(i,(t,fmt(a[t]) if a.get(t) is not None else DASH, fmt(b[t]) if b.get(t) is not None else DASH,
                     signed(a[t]-b[t]) if a.get(t) is not None and b.get(t) is not None else DASH)) for i,t in enumerate(stamps)])

    def _changes(self):
        p=self._new_page("Changes");p.rowconfigure(2,weight=1)
        row=tk.Frame(p,bg=PAPER);row.grid(row=0,column=0,sticky="ew",pady=(0,7))
        for name,var in [("From",self.from_stamp),("Through",self.through_stamp)]:
            label(row,name,9,MUTED,PAPER).pack(side="left",padx=(8,3))
            w=ttk.Entry(row,textvariable=var,width=21);w.pack(side="left");w.bind("<Return>",lambda _:self.custom_range())
        action(row,"Compare",self.custom_range,True).pack(side="left",padx=6)
        action(row,"Last update",lambda:self.change_range(False)).pack(side="left",padx=2)
        action(row,"All history",lambda:self.change_range(True)).pack(side="left",padx=2)
        strip=tk.Frame(p,bg=FOREST,padx=16,pady=11);strip.grid(row=1,column=0,sticky="ew")
        self.change_num=label(strip,size=27,color=MINT,bg=FOREST,bold=True);self.change_num.pack(side="left",padx=(0,18))
        self.change_text=label(strip,size=11,color=WHITE,bg=FOREST,justify="left");self.change_text.pack(side="left")
        f,self.drivers=tree(p,[("test","Measurement",240,"w"),("group","Category",203,"w"),("kind","Reason",123,"w"),
                                  ("start","From grade",90,"e"),("end","To grade",90,"e"),("impact","Body points",97,"e")])
        f.grid(row=2,column=0,sticky="nsew",pady=7)
        self.change_hint=label(p,size=9,color=MUTED,bg=PAPER,wraplength=1040,justify="left");self.change_hint.grid(row=3,column=0,sticky="w",pady=(0,3))

    def custom_range(self):
        self.change_preset="custom"
        self.draw_changes(default=False)

    def change_range(self,all_history):
        self.change_preset="all" if all_history else "last"
        stamps=sorted({r["timestamp"] for r in self.observations()})
        if not stamps:
            self.from_stamp.set("");self.through_stamp.set("")
        else:
            end=stamps[-1]
            before_first=(datetime.fromisoformat(stamps[0])-timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
            start=before_first if all_history or len(stamps)<2 else stamps[-2]
            self.from_stamp.set(start);self.through_stamp.set(end)
        self.draw_changes(default=False)

    def draw_changes(self,default=True):
        if default and self.change_preset!="custom":
            return self.change_range(self.change_preset=="all")
        if not self.from_stamp.get() or not self.through_stamp.get():
            table_rows(self.drivers,[]);self.change_num.configure(text=DASH);self.change_text.configure(text="Record a test to see its effect on the body score.");self.change_hint.configure(text="");return
        try:
            start=model.normalize_timestamp(self.from_stamp.get());end=model.normalize_timestamp(self.through_stamp.get())
            report=model.attribution(self.catalog,self.version,self.repo.observations,start,end)
        except DATA_ERRORS as exc:
            table_rows(self.drivers,[]);self.change_num.configure(text=DASH);self.change_text.configure(text="Check the comparison dates.");self.change_hint.configure(text="");self.status(str(exc),True);return
        self.from_stamp.set(start);self.through_stamp.set(end)
        self.change_num.configure(text=signed(report["delta"]))
        self.change_text.configure(text=f'Body points\n{points(report["before"])}  to  {points(report["after"])}')
        allocations=model.allocations_at_precision(report["rows"],report["delta"])
        table_rows(self.drivers,[(i,(r["name"],r["group"],r["kind"],points(r["before"]),points(r["after"]),signed(c))) for i,(r,c) in enumerate(zip(report["rows"],allocations))])
        self.change_hint.configure(text=("This version requires full coverage at both endpoints to assign body points." if report["delta"] is None else
            "First measurements show gains from new coverage. Simultaneous observations share interaction effects by averaging forward and reverse order. Displayed changes reconcile to the net."))

    def _what_if(self):
        page = self._new_page("What if?")
        page.rowconfigure(2, weight=1)
        heading = tk.Frame(page, bg=FOREST, padx=16, pady=10)
        heading.grid(row=0, column=0, sticky="ew")
        label(heading, "What moves your score?", 20, MINT, FOREST, True).pack(side="left")
        self.what_basis = label(heading, size=11, color=WHITE, bg=FOREST)
        self.what_basis.pack(side="right")
        options=tk.Frame(page,bg=PAPER)
        options.grid(row=1,column=0,sticky="ew",pady=7)
        options.columnconfigure(0,weight=1)
        helptext=label(options,"One more rep, second, inch or other unit of performance. Each row holds every other result fixed. A first result uses the first positive benchmark.",
            10,MUTED,PAPER,wraplength=790,justify="left")
        helptext.grid(row=0,column=0,sticky="ew",padx=(0,7))
        self.what_filter=textvar("Measured tests")
        self.what_filters=combo(options,self.what_filter,["Measured tests","First results","All tests"],16,self.draw_projection)
        self.what_filters.grid(row=0,column=1,sticky="e")
        options.bind("<Configure>",lambda e:helptext.configure(wraplength=max(290,e.width-self.what_filters.winfo_reqwidth()-18)))
        wrap, self.what_table = tree(page, [
            ("test", "Measurement", 230, "w"), ("current", "Current", 91, "e"),
            ("target", "Try this", 91, "e"), ("grade", "Test gain", 92, "e"),
            ("category", "Category gain", 105, "e"), ("body", "Body gain", 95, "e"),
            ("reason", "Scenario", 154, "w")
        ])
        wrap.grid(row=2, column=0, sticky="nsew")
        self.what_table.bind("<<TreeviewSelect>>", self.show_projection)
        controls=panel(page)
        controls.grid(row=3,column=0,sticky="ew",pady=(8,0))
        controls.columnconfigure(0, weight=1)
        self.what_name=label(controls,size=15,bold=True)
        self.what_name.grid(row=0,column=0,sticky="w",padx=12,pady=(6,0))
        self.what_detail=label(controls,size=10,color=MUTED,justify="left",wraplength=1000)
        self.what_detail.grid(row=1,column=0,sticky="ew",padx=12,pady=4)
        controls.bind("<Configure>",lambda e:self.what_detail.configure(wraplength=max(e.width-30,270)))
        form=tk.Frame(controls,bg=WHITE);form.grid(row=2,column=0,sticky="ew",padx=12,pady=(0,7))
        self.what_label=label(form,size=10);self.what_label.pack(side="left")
        self.what_target=textvar()
        self.what_input=ttk.Entry(form,textvariable=self.what_target,width=14)
        self.what_input.pack(side="left",padx=5)
        self.what_input.bind("<Return>",lambda _:self.change_projection())
        action(form,"Try target",self.change_projection,True).pack(side="left")
        action(form,"Use default",lambda:self.change_projection(reset=True)).pack(side="left",padx=5)
        self.what_help=label(form,"Targets stay in this view.",9,MUTED);self.what_help.pack(side="left",padx=7)
        self.what_assist_bar=tk.Frame(controls,bg=WHITE)
        self.what_assist_bar.grid(row=3,column=0,sticky="w",padx=12,pady=(0,7))
        self.what_assist_note=label(self.what_assist_bar,size=9,color=MUTED)
        self.what_assist_note.pack(side="left",padx=(0,7))
        self.what_assist_entry=textvar()
        ttk.Entry(self.what_assist_bar,textvariable=self.what_assist_entry,width=8).pack(side="left",padx=4)
        action(self.what_assist_bar,"Try assistance",self.try_assist).pack(side="left",padx=3)
        self.what_plate=action(self.what_assist_bar,"15 lb less assistance",lambda:self.try_assist(plate=True))
        self.what_plate.pack(side="left",padx=3)
        self.what_assist_bar.grid_remove()
        self.what_assist_targets={}
        self.what_targets={}
        self.what_rows={}
        self.what_context=None

    def draw_projection(self, focus=None):
        context=(str(self.repo.path),self.version["id"],self.cutoff)
        if context!=self.what_context:
            self.what_targets.clear()
            self.what_assist_targets.clear()
            self.what_filter.set("Measured tests" if any(m["active"] and m["current"] and m["current"]["value"]!="U" for m in self.snap["metrics"].values()) else "First results")
            self.what_context=context
        chosen=focus or next(iter(self.what_table.selection()),None)
        try:
            rows=model.sensitivity(self.catalog,self.version,self.repo.observations,self.cutoff,self.what_targets,assist_targets=self.what_assist_targets)
        except DATA_ERRORS as exc:
            self.status(str(exc),True)
            return False
        if self.what_filter.get()=="Measured tests":
            rows=[r for r in rows if r["current"] not in (None,"U")]
        elif self.what_filter.get()=="First results":
            rows=[r for r in rows if r["current"] in (None,"U")]
        self.what_rows={r["id"]:r for r in rows}
        self.what_basis.configure(text="Current body score   "+points(self.snap["overall"]))
        content=[]
        for r in rows:
            m=self.metrics[r["id"]]
            baseline=metric_value(m,r["current"]) if r["current"] is not None else "Unmeasured"
            scenario=r["kind"]
            if r["id"] in self.what_targets:
                scenario="Custom target"
            projected=metric_value(m,r["target"])
            if r["kind"]=="Assistance target":
                baseline=f'{r["assistance_before"]:g} lb assist'
                projected=f'{r["assistance_after"]:g} lb assist'
            content.append((r["id"],(m["name"],baseline,projected,
                                      signed(r["test_delta"]),signed(r["category_delta"]),signed(r["body_delta"]),scenario)))
        table_rows(self.what_table,content)
        if rows:
            iid=str(chosen) if chosen and self.what_table.exists(str(chosen)) else str(rows[0]["id"])
            self.what_table.selection_set(iid)
            self.what_table.see(iid)
        self.show_projection()
        return True

    def show_projection(self,_=None):
        selected=self.what_table.selection()
        if not selected:
            self.what_assist_bar.grid_remove()
            self.what_name.configure(text="No matching tests")
            self.what_detail.configure(text="Choose a different filter to see additional scenarios.")
            self.what_target.set("");self.what_label.configure(text="Target")
            return
        r=self.what_rows[int(selected[0])]
        m=self.metrics[r["id"]]
        self.what_name.configure(text=m["name"])
        details=[f'Test  {points(r["before"])} to {points(r["after"])}']
        event=group_for(self.version,r["id"])
        if event and len(event["ids"])==2:
            details.append(f'Paired grade  {points(r["paired_before"])} to {points(r["paired_after"])}')
        details+=[f'{r["group"]}  {points(r["category_before"])} to {points(r["category_after"])}',
                  f'Body  {points(r["body_before"])} to {points(r["body_after"])}']
        current=self.snap["metrics"][r["id"]]["current"]
        if current and event and event.get("assist") and current["value"]==0 and current.get("assistance") and current.get("body_weight"):
            self.what_assist_bar.grid()
            self.what_assist_note.configure(text=f'Six-rep assistance at {current["body_weight"]:g} lb body weight (lb)')
            self.what_assist_entry.set(f'{self.what_assist_targets.get(r["id"],current["assistance"]):g}')
            self.what_plate.state(["!disabled"] if current["assistance"]>15 else ["disabled"])
        else:
            self.what_assist_bar.grid_remove()
        self.what_detail.configure(text="    |    ".join(details))
        self.what_label.configure(text=f'Custom target ({m["unit"]})')
        self.what_target.set(model.format_value(m,r["target"]))
        self.what_help.configure(text="Targets stay in this view.",fg=MUTED)

    def change_projection(self,reset=False):
        selected=self.what_table.selection()
        if not selected:return
        mid=int(selected[0])
        current_targets=self.what_targets.copy()
        previous_assist=self.what_assist_targets.copy()
        if reset:self.what_targets.pop(mid,None)
        else:
            try:
                target=model.parse_value(self.metrics[mid],self.what_target.get())
                if target in (None,"U"):raise ValueError("Enter a numeric target.")
                self.what_targets[mid]=target
            except DATA_ERRORS as exc:
                self.what_help.configure(text=str(exc),fg=RUST);return
        self.what_assist_targets.pop(mid,None)
        if not self.draw_projection(mid):
            self.what_targets=current_targets
            self.what_assist_targets=previous_assist

    def try_assist(self,plate=False):
        selected=self.what_table.selection()
        if not selected:return
        mid=int(selected[0])
        record=self.snap["metrics"][mid]["current"]
        try:
            assistance=record["assistance"]-15 if plate else float(self.what_assist_entry.get())
            if not math.isfinite(assistance) or not 0<assistance<=record["body_weight"]:
                raise ValueError("Use a positive assistance load at or below your recorded body weight.")
        except (KeyError,TypeError,ValueError) as exc:
            self.what_help.configure(text=str(exc),fg=RUST)
            return
        prev_targets=self.what_targets.copy()
        prev_assist=self.what_assist_targets.copy()
        self.what_targets.pop(mid,None)
        self.what_assist_targets[mid]=assistance
        if not self.draw_projection(mid):
            self.what_targets=prev_targets
            self.what_assist_targets=prev_assist


    def _models(self):
        p=self._new_page("Models");p.columnconfigure(0,weight=2,uniform="mod");p.columnconfigure(1,weight=3,uniform="mod");p.rowconfigure(2,weight=1)
        top=tk.Frame(p,bg=PAPER);top.grid(row=0,column=0,columnspan=2,sticky="ew",pady=5)
        self.model_title=label(top,size=18,color=FOREST,bg=PAPER,bold=True);self.model_title.pack(side="left")
        action(top,"Export model",self.export_model).pack(side="right",padx=2)
        action(top,"Import model",self.import_model).pack(side="right",padx=2)
        action(top,"Create version",self.clone_model,True).pack(side="right",padx=2)
        self.model_summary=label(p,size=10,color=MUTED,bg=PAPER,wraplength=1070,justify="left")
        self.model_summary.grid(row=1,column=0,columnspan=2,sticky="ew",pady=(0,8))
        l=panel(p);l.grid(row=2,column=0,sticky="nsew",padx=(0,5));l.columnconfigure(0,weight=1);l.rowconfigure(1,weight=1)
        label(l,"Category and test weights",13,bold=True).grid(row=0,column=0,sticky="w",padx=9,pady=5)
        f,self.roster=tree(l,[("n","Category / test",205,"w"),("wt","Weight",65,"e")]);f.grid(row=1,column=0,sticky="nsew",padx=6,pady=3)
        self.roster.bind("<<TreeviewSelect>>",self.describe_model)
        rr=panel(p);rr.grid(row=2,column=1,sticky="nsew",padx=(5,0));rr.columnconfigure(0,weight=1);rr.rowconfigure(4,weight=1)
        self.curve_title=label(rr,size=15,bold=True,wraplength=480);self.curve_title.grid(row=0,column=0,sticky="w",padx=12,pady=8)
        self.curve_text=label(rr,size=10,color=MUTED,wraplength=480,justify="left");self.curve_text.grid(row=1,column=0,sticky="ew",padx=12,pady=(0,6))
        rr.bind("<Configure>",lambda e:self.curve_text.configure(wraplength=max(280,e.width-32)))
        self.curve=tk.Canvas(rr,bg=WHITE,height=123,highlightthickness=0);self.curve.grid(row=2,column=0,sticky="ew",padx=10)
        self.curve.bind("<Configure>",self.describe_model)
        f,self.anchors=tree(rr,[("raw","Measurement",165,"w"),("grade","Grade",139,"e")],height=5);f.grid(row=4,column=0,sticky="nsew",padx=7,pady=5)
        self.curve_note=label(rr,size=9,color=MUTED,wraplength=450,justify="left");self.curve_note.grid(row=5,column=0,sticky="w",padx=10,pady=6)

    def draw_models(self):
        self.model_title.configure(text=self.version["name"]);self.model_summary.configure(text=self.version.get("description",""))
        selected=next(iter(self.roster.selection()),None)
        self.roster_items=[]
        group_sum=sum(g["weight"] for g in self.version["groups"])
        for g in self.version["groups"]:
            self.roster_items.append(("category",g,g["name"],g["weight"]/group_sum))
            es=[e for e in self.version["events"] if e["group"]==g["name"]]
            denom=sum(e["weight"] for e in es)
            for e in es:self.roster_items.append(("test",e,"    "+e["name"],e["weight"]/denom))
        table_rows(self.roster,[(i,(row[2],f"{row[3]:.2%}")) for i,row in enumerate(self.roster_items)])
        choice=selected if selected and self.roster.exists(selected) else "1"
        if self.roster.exists(choice):self.roster.selection_set(choice)
        self.describe_model()

    def describe_model(self,_=None):
        selection=self.roster.selection()
        if not selection or not hasattr(self,"roster_items"):return
        kind,item,_,share=self.roster_items[int(selection[0])]
        self.curve_title.configure(text=item["name"]);self.curve.delete("all")
        if kind=="category":
            self.curve_text.configure(text=f'{share:.2%} of the body weighting. Within this category the weighted power mean uses exponent {item["power"]:g}.')
            self.curve_note.configure(text=f'The body-level exponent is {self.version["body_power"]:g}.')
            table_rows(self.anchors,[]);return
        metric=self.metrics[item["ids"][0]];weights=self.version["side_low_weight"]
        text=item.get("rationale") or metric["protocol"]
        self.curve_text.configure(text=text)
        self.curve_note.configure(text=f'{share:.2%} of {item["group"]}. Above the last benchmark: '+("full credit" if item["tail"]=="cap" else "logarithmic gains")+
            (f". The weaker side receives {weights:.1%} of the paired grade." if len(item["ids"])==2 else "."))
        table_rows(self.anchors,[(i,(metric_value(metric,raw) if raw is not None else "Zero speed",points(grade))) for i,(raw,grade) in enumerate(item["knots"])])
        knots=[(float(raw),grade) for raw,grade in item["knots"] if raw is not None]
        if len(knots)<2:return
        test_id=item["ids"][0];minimum=min(r for r,_ in knots);maximum=max(r for r,_ in knots)
        if maximum<=minimum:return
        w=max(100,self.curve.winfo_width());h=max(65,self.curve.winfo_height())
        xl,xr,yt,yb=45,w-12,9,h-20
        high=max(g for _,g in knots)
        if high<=0:return
        x=lambda r:xl+(r-minimum)/(maximum-minimum)*(xr-xl)
        y=lambda g:yb-(g/high)*(yb-yt)
        for goal in (0,high/2,high):
            yy=y(goal);self.curve.create_line(xl,yy,xr,yy,fill=BORDER);self.curve.create_text(xl-4,yy,anchor="e",text=f"{goal:,.0f}",fill=MUTED,font=(DISPLAY,8))
        raw_samples=sorted({minimum+i*(maximum-minimum)/90 for i in range(91)}|{a for a,_ in knots})
        # Evaluate the model on valid raw observations. Repetition tests use integer samples.
        if metric["kind"]=="count":raw_samples=sorted({round(r) for r in raw_samples})
        coords=[]
        for r in raw_samples:
            try:g=self.grade(self.version,{"id":test_id,"value":r})
            except ValueError:continue
            if g is not None:coords.extend((x(r),y(g)))
        if len(coords)>=4:self.curve.create_line(*coords,fill=GREEN,width=2)
        for r,g in knots:
            self.curve.create_oval(x(r)-3,y(g)-3,x(r)+3,y(g)+3,fill=GREEN,outline="")
        self.curve.create_text(xl,h-2,anchor="sw",text=metric_value(metric,minimum),fill=MUTED,font=(DISPLAY,8))
        self.curve.create_text(xr,h-2,anchor="se",text=metric_value(metric,maximum),fill=MUTED,font=(DISPLAY,8))

    def add_test(self):
        if not self.commit():return
        w=tk.Toplevel(self.root);w.title("Add a test");w.transient(self.root);w.configure(bg=WHITE,padx=16,pady=12)
        w.columnconfigure(1,weight=1)
        label(w,"New test",18,bold=True).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,10))
        fields={k:tk.StringVar(w,value=v) for k,v in (("name",""),("unit",""),("kind","number"),("direction","higher"))}
        pairs=tk.BooleanVar(w,value=False)
        for i,(key,title) in enumerate((("name","Test name"),("unit","Unit"),("kind","Measurement type"),("direction","Better performance")),1):
            label(w,title,10).grid(row=i,column=0,sticky="w",padx=(0,11),pady=3)
            choices={"kind":["number","count","signed","positive","duration"],"direction":["higher","lower"]}.get(key)
            field=combo(w,fields[key],choices,24) if choices else ttk.Entry(w,textvariable=fields[key],width=36)
            field.grid(row=i,column=1,sticky="ew",pady=3)
            if key=="name":field.focus_set()
        label(w,"Use seconds for durations. A signed measurement accepts negative values.",9,MUTED,wraplength=410).grid(row=5,column=0,columnspan=2,sticky="w",pady=5)
        ttk.Checkbutton(w,text="Record left and right sides separately",variable=pairs).grid(row=6,column=0,columnspan=2,sticky="w",pady=4)
        label(w,"Repeatable test instructions",10).grid(row=7,column=0,columnspan=2,sticky="w",pady=(7,3))
        instructions=tk.Text(w,height=4,width=47,wrap="word",font=(DISPLAY,10),highlightcolor=GREEN,highlightthickness=1,relief="solid",bd=0)
        instructions.grid(row=8,column=0,columnspan=2,sticky="ew")
        error=label(w,"A test becomes scored when a model includes its ID.",9,MUTED,wraplength=420)
        error.grid(row=9,column=0,columnspan=2,sticky="w",pady=8)
        def add():
            base={k:var.get().strip() for k,var in fields.items()}
            base["protocol"]=instructions.get("1.0","end").strip()
            base["event"]=base["name"]
            next_id=max(self.metrics,default=0)+1
            sides=["Left","Right"] if pairs.get() else [""]
            tests=[dict(base,id=next_id+i,side=side,name=base["name"]+(" / "+side if side else "")) for i,side in enumerate(sides)]
            try:
                model.validate_catalog(self.catalog+tests)
                self.repo.add_tests(tests)
            except DATA_ERRORS as exc:
                error.configure(text=str(exc),fg=RUST);return
            w.destroy();self._load_data();self.pick_test(next_id);self.status("Added "+base["name"]+".")
        action(w,"Add to workbook",add,True).grid(row=10,column=1,sticky="e",pady=4)
        w.grab_set()

    def publish(self,bundle):
        if not isinstance(bundle,dict):raise ValueError("Choose a JSON model object or a model-and-catalog bundle.")
        version=bundle.get("model",bundle)
        supplied=bundle.get("catalog",[]) if "model" in bundle else []
        if not isinstance(version,dict) or not isinstance(supplied,list):
            raise ValueError("The model must be an object and the catalog must be a list of test definitions.")
        fresh=[]
        for m in supplied:
            if not isinstance(m,dict) or "id" not in m:raise ValueError("Each catalog entry needs a test ID.")
            current=self.metrics.get(m["id"])
            if current is None:fresh.append(m)
            elif current!=m:raise ValueError(f'Test ID {m["id"]} has a different definition in this workbook.')
        if version.get("id") in self.versions:raise ValueError("This version ID already exists. Give the new version a unique ID.")
        complete=self.catalog+fresh
        model.validate_catalog(complete);model.validate_version(complete,version)
        self.repo.import_model(version,fresh)
        self._load_data()
        if self.repo.selected_model!=version["id"]:
            self.repo.select_model(version["id"]);self._load_data()
        self.render();self.status(f'Added model {version["name"]} [{version["id"]}].')

    def import_model(self):
        if not self.commit():return
        p=filedialog.askopenfilename(parent=self.root,title="Import scoring model",filetypes=[("Model JSON","*.json")])
        if not p:return
        try:self.publish(json.loads(Path(p).read_text(encoding="utf-8")))
        except DATA_ERRORS as exc:messagebox.showerror("Import model",str(exc),parent=self.root)

    def export_model(self):
        dest=filedialog.asksaveasfilename(parent=self.root,title="Export scoring model",initialfile="fitness-model.json",defaultextension=".json",filetypes=[("Model JSON","*.json")])
        if not dest:return
        used={mid for e in self.version["events"] for mid in e["ids"]}
        bundle={"model":self.version,"catalog":[m for m in self.catalog if m["id"] in used]}
        try:Path(dest).write_text(json.dumps(bundle,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        except OSError as exc:messagebox.showerror("Export model",str(exc),parent=self.root);return
        self.status(f"Exported {Path(dest).name}.")

    def clone_model(self):
        if not self.commit():return
        if self.version["id"]=="1.1":
            self.status("Choose model 2.0 or a later version to create a model with the permanent categories.",True)
            return
        w=tk.Toplevel(self.root);w.title("Create scoring version");w.transient(self.root);w.configure(bg=WHITE,padx=14,pady=10)
        w.geometry(f"{min(850,w.winfo_screenwidth()-40)}x{min(690,w.winfo_screenheight()-80)}")
        w.columnconfigure(0,weight=1);w.rowconfigure(3,weight=1)
        label(w,"Create scoring version",18,bold=True).grid(row=0,column=0,sticky="w")
        header=tk.Frame(w,bg=WHITE);header.grid(row=1,column=0,sticky="ew",pady=7)
        header.columnconfigure(3,weight=1)
        base=self.version["id"]+".custom";i=1;vid=base
        while vid in self.versions:i+=1;vid=f"{base}{i}"
        identifier=tk.StringVar(w,value=vid);name=tk.StringVar(w,value=self.version["name"]+" custom")
        for col,title,var,width in ((0,"Version ID",identifier,16),(2,"Name",name,32)):
            label(header,title,9,MUTED).grid(row=0,column=col,sticky="w",padx=(0,4))
            ttk.Entry(header,textvariable=var,width=width).grid(row=0,column=col+1,sticky="ew",padx=(0,8))
        label(w,"Select a category or test to change its weight and benchmarks. Advanced settings and test membership can be edited in the definition.",10,MUTED,wraplength=690,justify="left").grid(row=2,column=0,sticky="w",pady=(0,6))
        book=ttk.Notebook(w);book.grid(row=3,column=0,sticky="nsew")
        design=tk.Frame(book,bg=WHITE,padx=8,pady=8);advanced=tk.Frame(book,bg=WHITE,padx=6,pady=6)
        book.add(design,text="Weights and benchmarks");book.add(advanced,text="Full definition")
        design.columnconfigure(0,weight=1);design.columnconfigure(1,weight=2);design.rowconfigure(0,weight=1)
        left=tk.Frame(design,bg=WHITE);left.grid(row=0,column=0,sticky="nsew",padx=(0,7));left.rowconfigure(0,weight=1);left.columnconfigure(0,weight=1)
        listing=tk.Listbox(left,exportselection=False,width=22,relief="flat",font=(DISPLAY,10),selectbackground=PALE,selectforeground=DARK)
        listing.grid(row=0,column=0,sticky="nsew");scroll=ttk.Scrollbar(left,command=listing.yview);scroll.grid(row=0,column=1,sticky="ns");listing["yscrollcommand"]=scroll.set
        right=tk.Frame(design,bg=WHITE);right.grid(row=0,column=1,sticky="nsew");right.columnconfigure(0,weight=1);right.rowconfigure(5,weight=1)
        title=label(right,size=14,bold=True,wraplength=320);title.grid(row=0,column=0,sticky="w",pady=5)
        label(right,"Relative weight",9,MUTED).grid(row=1,column=0,sticky="w")
        weight=tk.StringVar(w);weight_box=ttk.Entry(right,textvariable=weight,width=14);weight_box.grid(row=2,column=0,sticky="w",pady=4)
        kt=label(right,"Benchmarks",10,bold=True);kt.grid(row=3,column=0,sticky="w",pady=(8,2))
        caption=label(right,size=9,color=MUTED,wraplength=390,justify="left");caption.grid(row=4,column=0,sticky="w",pady=(0,4))
        knots=tk.Text(right,wrap="none",height=10,width=27,font=(MONO,10),relief="solid",bd=1);knots.grid(row=5,column=0,sticky="nsew")
        advanced.rowconfigure(0,weight=1);advanced.columnconfigure(0,weight=1)
        detail=tk.Text(advanced,wrap="none",font=(MONO,10),undo=True)
        detail.grid(row=0,column=0,sticky="nsew")
        sy=ttk.Scrollbar(advanced,orient="vertical",command=detail.yview);sy.grid(row=0,column=1,sticky="ns")
        sx=ttk.Scrollbar(advanced,orient="horizontal",command=detail.xview);sx.grid(row=1,column=0,sticky="ew")
        detail.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        bottom=tk.Frame(w,bg=WHITE);bottom.grid(row=4,column=0,sticky="ew",pady=(7,0))
        error=label(bottom,"The new version recalculates your existing history.",9,MUTED,wraplength=535,justify="left");error.pack(side="left",fill="x",expand=True)
        draft=json.loads(json.dumps(self.version));items=[];current=[None];active=["design"]
        def populate():
            items.clear();listing.delete(0,"end")
            for g in draft["groups"]:
                items.append((False,g));listing.insert("end",g["name"])
                for e in draft["events"]:
                    if e["group"]==g["name"]:
                        items.append((True,e));listing.insert("end","    "+e["name"])
            current[0]=None
            if items:listing.selection_set(0);show(0)
        def show(idx):
            current[0]=idx;event,item=items[idx]
            title.configure(text=item["name"]);weight.set(f'{item["weight"]:g}')
            knots.configure(state="normal");knots.delete("1.0","end")
            if event:
                unit=self.metrics[item["ids"][0]]["unit"]
                caption.configure(text=f"Raw measurement ({unit}), then points. One pair per line. Enter null for the zero-speed boundary.")
                for raw,pts in item["knots"]:
                    knots.insert("end",f'{json.dumps(raw)}, {pts:g}\n')
            else:
                caption.configure(text="A category combines the scores of its member tests.");knots.configure(state="disabled")
        def apply():
            idx=current[0]
            if idx is None:return
            event,item=items[idx];value=float(weight.get())
            if not math.isfinite(value) or value<=0:raise ValueError("Enter a positive finite weight.")
            if event:
                pairs=[json.loads("["+ln+"]") for ln in knots.get("1.0","end").splitlines() if ln.strip()]
                if any(len(p)!=2 for p in pairs):raise ValueError("Use one raw measurement and one grade on each line.")
                item["knots"]=pairs
            item["weight"]=value
        def pick(_=None):
            sel=listing.curselection()
            if not sel or sel[0]==current[0]:return
            try:apply()
            except DATA_ERRORS as exc:
                error.configure(text=str(exc),fg=RUST);listing.selection_clear(0,"end");listing.selection_set(current[0]);return
            show(sel[0])
        listing.bind("<<ListboxSelect>>",pick)
        def read_json():
            raw=json.loads(detail.get("1.0","end"));raw["id"]=identifier.get().strip();raw["name"]=name.get().strip()
            model.validate_version(self.catalog,raw)
            draft.clear();draft.update(raw)
        def switch(_=None):
            pane=book.select()
            if pane==str(advanced) and active[0]=="design":
                try:apply()
                except DATA_ERRORS as exc:error.configure(text=str(exc),fg=RUST);book.select(design);return
                detail.delete("1.0","end");detail.insert("end",json.dumps({k:v for k,v in draft.items() if k not in ("id","name")},indent=2,ensure_ascii=False));active[0]="advanced"
            elif pane==str(design) and active[0]=="advanced":
                try:read_json()
                except DATA_ERRORS as exc:error.configure(text=str(exc),fg=RUST);book.select(advanced);return
                active[0]="design";populate()
        def save():
            try:
                if active[0]=="advanced":read_json()
                else:apply()
                draft["id"]=identifier.get().strip();draft["name"]=name.get().strip()
                self.publish(draft)
            except DATA_ERRORS as exc:error.configure(text=str(exc),fg=RUST);return
            w.destroy()
        book.bind("<<NotebookTabChanged>>",switch)
        action(bottom,"Create version",save,True).pack(side="right")
        populate();w.grab_set()


def main(args=None):
    parser=argparse.ArgumentParser(description="Open a local fitness workbook in the Track Meat desktop app.")
    parser.add_argument("file",nargs="?",help="Path to an ODS workbook")
    parser.add_argument("--workbook",dest="workbook",help="Path to an ODS workbook")
    options=parser.parse_args(args)
    path=Path(options.workbook or options.file or load_last()).expanduser()
    try:root=tk.Tk(className="TrackMeat")
    except tk.TclError as exc:
        print(f"Track Meat needs a desktop display: {exc}",file=sys.stderr);return 1
    root.withdraw()
    try:
        repo=Workbook(path)
    except DATA_ERRORS as exc:
        messagebox.showerror("Open fitness workbook",str(exc),parent=root)
        root.destroy();return 1
    FitnessApp(root,repo);remember(repo.path);root.deiconify();root.mainloop()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
