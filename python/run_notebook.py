"""Runs a notebook top to bottom and saves it as it goes (after every cell, and every few seconds during a long one),
so its outputs can be watched in the editor while it runs.

    python3 python/run_notebook.py python/experiments/<name>.ipynb

It stops at the first cell that raises. Model answers in these notebooks are cached, so running one again is free."""
import argparse
import os
import threading
import time

import nbformat
from nbclient import NotebookClient

parser = argparse.ArgumentParser()
parser.add_argument('path')
parser.add_argument('--every', type=float, default=10, help='seconds between saves during a cell')
args = parser.parse_args()

nb = nbformat.read(args.path, as_version=4)
for cell in nb.cells:
    if cell.cell_type == 'code':
        cell.outputs, cell.execution_count = [], None
lock, done = threading.Lock(), threading.Event()


def save():
    with lock:
        for _ in range(3):
            try:
                nbformat.write(nb, args.path)
                return
            except RuntimeError:  # outputs changed while writing
                time.sleep(0.2)


def saver():
    while not done.wait(args.every):
        save()


def started(cell, cell_index, **_):
    print(f'cell {cell_index}: running', flush=True)
    save()


def finished(cell, cell_index, **_):
    errors = [o for o in cell.get('outputs', []) if o.get('output_type') == 'error']
    print(f"cell {cell_index}: {'ERROR ' + errors[0].get('ename', '') if errors else 'done'}", flush=True)
    save()


client = NotebookClient(nb, timeout=None, kernel_name='python3', allow_errors=False,
                        resources={'metadata': {'path': os.path.dirname(os.path.abspath(args.path))}},
                        on_cell_execute=started, on_cell_executed=finished)
thread = threading.Thread(target=saver, daemon=True)
thread.start()
try:
    client.execute()
finally:
    done.set()
    save()
    print('saved', args.path, flush=True)
