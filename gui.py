"""Desktop window (Tkinter). All heavy work runs in a worker thread."""
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import core
from .core import CompareOutput, S_MATCH
from .diagnostics import get_logger
from .export import export_guest_counts, export_results
from .parsers import ReportError, parse_opera, parse_vicas

TITLE = 'Room Tally Checker'
GOOD, BAD, WARN = '#e5f4e8', '#ffe2e2', '#fff4cc'
ALL_ROWS, ISSUES = 'All rows', 'Issues only'


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(TITLE)
        self.geometry('1150x760')
        self.minsize(920, 600)
        self.log = get_logger()
        self.opera_path = self.vicas_path = ''
        self.opera = self.vicas = None
        self.output: CompareOutput = None
        self.q: queue.Queue = queue.Queue()
        self._build()
        self.after(100, self._poll)

    # ------------------------------------------------------------------ layout
    def _build(self):
        root = ttk.Frame(self, padding=12)
        root.pack(fill='both', expand=True)
        ttk.Label(root, text=TITLE, font=('Segoe UI', 18, 'bold')).pack(anchor='w')
        ttk.Label(root, text='Compare the Opera and Vicas PDF reports. Works offline; nothing leaves this computer.',
                  foreground='#555').pack(anchor='w', pady=(0, 8))

        f = ttk.LabelFrame(root, text='1-2  Select the PDF reports', padding=8)
        f.pack(fill='x')
        f.columnconfigure(1, weight=1)
        ttk.Button(f, text='Opera PDF…', width=16, command=lambda: self._pick('opera')).grid(row=0, column=0, pady=2)
        self.op_lbl = ttk.Label(f, text='not selected', foreground='#777')
        self.op_lbl.grid(row=0, column=1, sticky='w', padx=8)
        ttk.Button(f, text='Vicas PDF…', width=16, command=lambda: self._pick('vicas')).grid(row=1, column=0, pady=2)
        self.vi_lbl = ttk.Label(f, text='not selected', foreground='#777')
        self.vi_lbl.grid(row=1, column=1, sticky='w', padx=8)

        bar = ttk.Frame(root)
        bar.pack(fill='x', pady=8)
        ttk.Label(bar, text='3  Name matching:').pack(side='left')
        self.mode = tk.StringVar(value='moderate')
        ttk.Radiobutton(bar, text='Moderate (2+ shared words)', variable=self.mode, value='moderate', command=self._mode_changed).pack(side='left', padx=6)
        ttk.Radiobutton(bar, text='Strict (same words, same order)', variable=self.mode, value='strict', command=self._mode_changed).pack(side='left', padx=6)
        self.btn_compare = ttk.Button(bar, text='4  Compare', command=self._compare)
        self.btn_compare.pack(side='left', padx=14)
        self.btn_export = ttk.Button(bar, text='6  Export Excel', command=self._export, state='disabled')
        self.btn_export.pack(side='left')
        self.btn_gc = ttk.Button(bar, text='Guest Count Report', command=self._export_gc, state='disabled')
        self.btn_gc.pack(side='left', padx=6)
        self.btn_warn = ttk.Button(bar, text='Warnings (0)', command=self._show_warnings, state='disabled')
        self.btn_warn.pack(side='left')
        ttk.Button(bar, text='Clear', command=self._clear).pack(side='right')

        self.progress = ttk.Progressbar(root, mode='determinate', maximum=100)
        self.progress.pack(fill='x')
        self.status = ttk.Label(root, text='Select both PDF reports, then click Compare.', font=('Segoe UI', 10, 'bold'))
        self.status.pack(anchor='w', pady=(6, 2))

        mid = ttk.Frame(root)
        mid.pack(fill='x')
        self.summary = ttk.Label(mid, text='', justify='left')
        self.summary.pack(side='left', anchor='n')
        self.chart = tk.Canvas(mid, width=200, height=110, highlightthickness=0)
        self.chart.pack(side='right')

        flt = ttk.Frame(root)
        flt.pack(fill='x', pady=(6, 2))
        ttk.Label(flt, text='Show:').pack(side='left')
        self.filter = tk.StringVar(value=ISSUES)
        cb = ttk.Combobox(flt, textvariable=self.filter, state='readonly', width=30,
                          values=[ISSUES, ALL_ROWS] + core.ALL_STATUSES)
        cb.pack(side='left', padx=6)
        cb.bind('<<ComboboxSelected>>', lambda e: self._fill())
        ttk.Label(flt, text='Search room / name:').pack(side='left', padx=(12, 0))
        self.search = tk.StringVar()
        self.search.trace_add('write', lambda *a: self._fill())
        ttk.Entry(flt, textvariable=self.search, width=24).pack(side='left', padx=6)

        frm = ttk.Frame(root)
        frm.pack(fill='both', expand=True)
        cols = ('room', 'opera', 'og', 'vicas', 'vg', 'status', 'hint')
        self.tree = ttk.Treeview(frm, columns=cols, show='headings', height=12)
        for c, t, w, a in [('room', 'Room', 60, 'center'), ('opera', 'Opera guest', 220, 'w'),
                           ('og', 'Opera', 55, 'center'), ('vicas', 'Vicas guest', 220, 'w'),
                           ('vg', 'Vicas', 55, 'center'), ('status', 'Result', 190, 'w'),
                           ('hint', 'Review hint', 230, 'w')]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a)
        sy = ttk.Scrollbar(frm, orient='vertical', command=self.tree.yview)
        sx = ttk.Scrollbar(frm, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscroll=sy.set, xscroll=sx.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        sy.grid(row=0, column=1, sticky='ns')
        sx.grid(row=1, column=0, sticky='ew')
        frm.rowconfigure(0, weight=1)
        frm.columnconfigure(0, weight=1)
        self.tree.tag_configure('good', background=GOOD)
        self.tree.tag_configure('bad', background=BAD)
        self.tree.tag_configure('hint', background=WARN)
        self.tree.bind('<<TreeviewSelect>>', self._select)
        self.reason = ttk.Label(root, text='Select a row to see the reason.', wraplength=1050, foreground='#333')
        self.reason.pack(anchor='w', pady=(6, 0))
        ttk.Label(root, text='Report dates and times are never read or compared.', foreground='#777').pack(anchor='w')

    # ------------------------------------------------------------------ actions
    def _pick(self, which):
        p = filedialog.askopenfilename(title=f'Select the {which.title()} PDF',
                                       filetypes=[('PDF files', '*.pdf;*.PDF'), ('All files', '*.*')])
        if not p:
            return
        if which == 'opera':
            self.opera_path = p
            self.op_lbl.config(text=os.path.basename(p), foreground='#000')
        else:
            self.vicas_path = p
            self.vi_lbl.config(text=os.path.basename(p), foreground='#000')

    def _clear(self):
        self.opera_path = self.vicas_path = ''
        self.opera = self.vicas = self.output = None
        self.op_lbl.config(text='not selected', foreground='#777')
        self.vi_lbl.config(text='not selected', foreground='#777')
        self.tree.delete(*self.tree.get_children())
        self.summary.config(text='')
        self.chart.delete('all')
        self.reason.config(text='Select a row to see the reason.')
        self.status.config(text='Select both PDF reports, then click Compare.')
        self.progress['value'] = 0
        for b in (self.btn_export, self.btn_gc, self.btn_warn):
            b.config(state='disabled')
        self.btn_warn.config(text='Warnings (0)')

    def _compare(self):
        if not self.opera_path or not self.vicas_path:
            messagebox.showwarning(TITLE, 'Please select both the Opera and the Vicas PDF first.')
            return
        self.btn_compare.config(state='disabled')
        self.progress['value'] = 0
        self.status.config(text='Reading the Opera report…')
        op, vi = self.opera_path, self.vicas_path

        def work():
            try:
                self.q.put(('status', 'Reading the Opera report…'))
                o = parse_opera(op, lambda i, n: self.q.put(('prog', 40 * i / n)))
                self.q.put(('status', 'Reading the Vicas report…'))
                v = parse_vicas(vi, lambda i, n: self.q.put(('prog', 40 + 50 * i / n)))
                self.q.put(('parsed', (o, v)))
            except ReportError as e:
                self.q.put(('error', str(e), None))
            except Exception as e:                       # unexpected: friendly text + log
                self.log.exception('unexpected error while reading')
                self.q.put(('error', 'Something unexpected went wrong while reading the files. '
                            'Details were saved in the logs folder.', type(e).__name__))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == 'prog':
                    self.progress['value'] = m[1]
                elif m[0] == 'status':
                    self.status.config(text=m[1])
                elif m[0] == 'parsed':
                    self._parsed(*m[1])
                elif m[0] == 'error':
                    self.btn_compare.config(state='normal')
                    self.progress['value'] = 0
                    self.status.config(text='Could not read the files.')
                    messagebox.showerror(TITLE, m[1])
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _parsed(self, o, v):
        self.btn_compare.config(state='normal')
        self.progress['value'] = 95
        self.log.info('parsed opera rooms=%s expected=%s | vicas actual=%s expected=%s',
                      len(o.records), o.expected, v.actual, v.expected)
        problems = [w for w in (o.warnings + v.warnings) if 'report says' in w]
        if problems:
            txt = '\n'.join(problems[:8])
            if not messagebox.askyesno(TITLE, 'The numbers read from the PDF do not match the totals printed on the '
                                       'report, so some rows may be missing:\n\n' + txt +
                                       '\n\nCompare anyway?'):
                self.status.config(text='Stopped: extraction did not match the report totals.')
                self.progress['value'] = 0
                return
        self.opera, self.vicas = o, v
        self._run_compare()

    def _mode_changed(self):
        if self.opera and self.vicas:
            self._run_compare()

    def _run_compare(self):
        out = core.compare(self.opera.records, self.vicas.records, self.mode.get())
        out.visitors_excluded = sum(1 for g in self.vicas.records if g.flag == 'V')
        out.warnings = self.opera.warnings + self.vicas.warnings + out.warnings
        self.output = out
        self.progress['value'] = 100
        c = out.counts()
        lines = [f"Rooms in Opera: {self.opera.actual.get('rooms')}    Vicas guests (P+E): {self.vicas.actual.get('guests')}    "
                 f"Visitors excluded: {out.visitors_excluded}",
                 f"Match: {out.matches} / {out.both} rooms in both reports   ({self._issue_text(c)})"]
        self.summary.config(text='\n'.join(lines))
        self.status.config(text=f'Done – {len(out.rows) - out.matches} row(s) need review.')
        self._chart(out)
        for b in (self.btn_export, self.btn_gc):
            b.config(state='normal')
        self.btn_warn.config(state='normal' if out.warnings else 'disabled', text=f'Warnings ({len(out.warnings)})')
        self._fill()
        self.log.info('compare mode=%s counts=%s', out.mode, c)

    @staticmethod
    def _issue_text(c):
        parts = [f'{n} {s}' for s, n in c.items() if n and s != S_MATCH]
        return ', '.join(parts) if parts else 'no issues'

    def _chart(self, out):
        cv = self.chart
        cv.delete('all')
        both = out.both
        if not both:
            return
        good = out.matches * 360 / both
        box = (10, 5, 100, 95)
        cv.create_arc(*box, start=90, extent=-good, fill='#3aa655', outline='white')
        if good < 360:
            cv.create_arc(*box, start=90 - good, extent=-(360 - good), fill='#d9534f', outline='white')
        cv.create_text(105, 100, text=f'{out.matches}/{both}', anchor='e', font=('Segoe UI', 9, 'bold'))
        cv.create_rectangle(108, 20, 118, 30, fill='#3aa655', outline='')
        cv.create_text(122, 25, text='Match', anchor='w', font=('Segoe UI', 8))
        cv.create_rectangle(108, 40, 118, 50, fill='#d9534f', outline='')
        cv.create_text(122, 45, text='Other', anchor='w', font=('Segoe UI', 8))

    def _fill(self):
        self.tree.delete(*self.tree.get_children())
        if not self.output:
            return
        f, q = self.filter.get(), self.search.get().strip().lower()
        self._visible = []
        for r in self.output.rows:
            if f == ISSUES and r.status == S_MATCH and not r.review_hint:
                continue
            if f not in (ISSUES, ALL_ROWS) and r.status != f:
                continue
            if q and q not in f'{r.room} {r.opera_name} {r.vicas_name}'.lower():
                continue
            tag = 'good' if r.status == S_MATCH else 'bad'
            if r.review_hint and r.status != S_MATCH:
                tag = 'hint' if r.review_hint.startswith(('Possible', 'Multi')) else tag
            self._visible.append(r)
            self.tree.insert('', 'end', iid=str(len(self._visible) - 1), tags=(tag,),
                             values=(r.room, r.opera_name, r.opera_guests, r.vicas_name, r.vicas_guests,
                                     r.status, r.review_hint))

    def _select(self, _e):
        s = self.tree.selection()
        if s:
            r = self._visible[int(s[0])]
            self.reason.config(text=f'Room {r.room}: {r.reason}' + (f'   [{r.review_hint}]' if r.review_hint else ''))

    def _show_warnings(self):
        w = tk.Toplevel(self)
        w.title('Warnings')
        w.geometry('720x420')
        t = tk.Text(w, wrap='word')
        t.pack(fill='both', expand=True)
        t.insert('1.0', '\n'.join(self.output.warnings))
        t.config(state='disabled')

    def _export(self):
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile='room_tally_results.xlsx',
                                         filetypes=[('Excel workbook', '*.xlsx')])
        if p:
            try:
                export_results(p, self.output)
                messagebox.showinfo(TITLE, 'The Excel report was saved.')
            except PermissionError:
                messagebox.showerror(TITLE, 'Could not save the file. If it is open in Excel, close it and try again.')
            except Exception:
                self.log.exception('export failed')
                messagebox.showerror(TITLE, 'The report could not be saved. Details were written to the logs folder.')

    def _export_gc(self):
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile='guest_count_report.xlsx',
                                         filetypes=[('Excel workbook', '*.xlsx')])
        if p:
            try:
                export_guest_counts(p, core.vicas_room_counts(self.vicas.records))
                messagebox.showinfo(TITLE, 'The guest count report was saved.')
            except PermissionError:
                messagebox.showerror(TITLE, 'Could not save the file. If it is open in Excel, close it and try again.')
            except Exception:
                self.log.exception('guest count export failed')
                messagebox.showerror(TITLE, 'The report could not be saved. Details were written to the logs folder.')


def main():
    App().mainloop()
