"""Time plots and descriptive statistics for the desktop scorecard."""

from bisect import bisect_left
from datetime import datetime
import tkinter as tk

from trend_stats import describe


class TimePlot(tk.Canvas):
    """A shared timestamp axis with hover values and gaps for missing observations."""

    def __init__(self, parent, height=200, dark=False):
        bg = "#173c35" if dark else "#fff"
        self.grid_color = "#47675b" if dark else "#dbe4df"
        self.ink = "#dbe8df" if dark else "#51625d"
        self.colors = ("#bdf189", "#ffcf83", "#b6cef9") if dark else ("#137452", "#b66020", "#576ab6")
        super().__init__(parent, height=height, width=230, background=bg, highlightthickness=0)
        self.dark = dark
        self.series = []
        self.empty = "Record a measurement to see its history."
        self.format_value = lambda y: f"{y:,.2f}"
        self.snap = []
        self.steps = False
        self.font_family = "TkDefaultFont"
        self.bind("<Configure>", self.draw)
        self.bind("<Motion>", self.hover)
        self.bind("<Leave>", lambda _: self.delete("hover"))

    def set(self, series, *, empty=None, formatter=None, steps=False):
        self.empty = empty or "Record a measurement to see its history."
        self.format_value = formatter or (lambda y: f"{y:,.2f}")
        self.steps = steps
        self.series = []
        for name, points in series:
            ordered = sorted(points, key=lambda p: p[0])
            self.series.append((name, [(datetime.fromisoformat(t), v) for t, v in ordered]))
        self.draw()

    def draw(self, _event=None):
        self.delete("all")
        self.snap = []
        w, h = self.winfo_width(), self.winfo_height()
        if w < 60 or h < 35:
            return
        all_points = [(d, v) for _, points in self.series for d, v in points if v is not None]
        fnt = (self.font_family, 9)
        if not all_points:
            self.create_text(12, h / 2, anchor="w", width=w - 24, text=self.empty, font=fnt, fill=self.ink)
            return
        first, last = min(d for d, _ in all_points), max(d for d, _ in all_points)
        lo, hi = min(v for _, v in all_points), max(v for _, v in all_points)
        pad = (hi-lo)*0.08 if hi > lo else max(abs(hi)*0.03, 1)
        low, high = lo-pad, hi+pad
        if lo >= 0:
            low = max(low, 0)
        ylabels = [high, low] if h < 130 else [high, (high+low)/2, low]
        textlabels = [self.format_value(v) for v in ylabels]
        left = min(w*0.25, max(43, max(len(t) for t in textlabels)*8+9))
        right, top, bottom = w-12, 12, h-25
        span = (last-first).total_seconds()

        def px(d):
            return left+(right-left)*((d-first).total_seconds()/span if span else 0.5)

        def py(v):
            return bottom-(bottom-top)*(v-low)/(high-low)

        for value, text in zip(ylabels,textlabels):
            y = py(value)
            self.create_line(left,y,right,y,fill=self.grid_color)
            self.create_text(left-7,y,text=text,fill=self.ink,font=fnt,anchor="e")
        for i,(name,points) in enumerate(self.series):
            color = self.colors[i%len(self.colors)]
            path = []
            def flush():
                if len(path) >= 4:
                    self.create_line(*path, fill=color, width=2, dash=(5,3) if i else ())
                if path:
                    x, y = path[-2:]
                    self.create_oval(x-3,y-3,x+3,y+3,fill=color,outline="")
                path.clear()
            for d,value in points:
                if value is None:
                    flush()
                    continue
                x,y = px(d),py(value)
                if self.steps and path:
                    path.extend((x,path[-1]))
                path.extend((x,y))
                self.snap.append((x, d, name, value, color))
            flush()
        self.snap.sort(key=lambda r:r[0])
        self.snap_x = [r[0] for r in self.snap]
        fmt = "%H:%M:%S" if first.date()==last.date() else "%Y-%m-%d"
        self.create_text(left,h-2,text=first.strftime(fmt),anchor="sw",fill=self.ink,font=fnt)
        if last != first:
            self.create_text(right,h-2,text=last.strftime(fmt),anchor="se",fill=self.ink,font=fnt)

    def hover(self,event):
        self.delete("hover")
        if not self.snap:
            return
        idx = bisect_left(self.snap_x,event.x)
        candidates = self.snap[max(0,idx-1):idx+1]
        x,stamp,_,_,_ = min(candidates,key=lambda r:abs(r[0]-event.x))
        rows = []
        for _,d,name,value,_ in self.snap[bisect_left(self.snap_x,x):]:
            if d != stamp:
                break
            rows.append(f"{name}  {self.format_value(value)}")
        text = stamp.strftime("%Y-%m-%d %H:%M:%S") + "\n" + "\n".join(rows)
        self.create_line(x,3,x,self.winfo_height()-18,fill=self.ink,dash=(2,3),tags="hover")
        pos = x+10 if x < self.winfo_width()/2 else x-10
        anchor = "nw" if x < self.winfo_width()/2 else "ne"
        label = self.create_text(pos,7,anchor=anchor,text=text,fill="#fff",font=(self.font_family,9),tags="hover")
        a,b,c,d = self.bbox(label)
        box = self.create_rectangle(a-5,b-3,c+5,d+3,fill="#253a34",outline="",tags="hover")
        self.tag_lower(box,label)
