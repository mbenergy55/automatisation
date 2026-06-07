# -*- coding: utf-8 -*-
import json
import os
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog
from tkinter import ttk

from monday_documents_core import BOARD_CONFIGS, FILE_COLUMN_TITLE, TARGET_GROUP_TITLE, run_documents_watcher

SAVE_ROOT = r"G:\Mon Drive\NEW BM ACTION"
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config_documents.json")
FALLBACK_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")


def load_api_key():
    k = os.environ.get("MONDAY_API_KEY", "").strip()
    if k:
        return k
    for path in [CONFIG_PATH, FALLBACK_CONFIG_PATH]:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                k = (cfg.get("MONDAY_API_KEY") or "").strip()
                if k:
                    return k
            except Exception:
                pass
    return ""


def save_api_key(api_key: str):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"MONDAY_API_KEY": api_key}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def main():
    api_key = load_api_key()
    stop_event = threading.Event()
    worker_thread = None

    root = tk.Tk()
    root.title("BM DOCUMENTS CLIENTS - Automatique")
    root.geometry("860x590")
    root.resizable(False, False)

    status_var = tk.StringVar(value="Pret.")
    last_done_var = tk.StringVar(value="Dernier dossier: -")

    selected_vars = {}
    for b in BOARD_CONFIGS:
        selected_vars[b["id"]] = tk.BooleanVar(value=False)

    def ui_set_status(msg: str):
        status_var.set(msg)

    def ui_set_done(info: dict):
        last_done_var.set(
            f"Dernier dossier: {info.get('client')} - TERMINE | board {info.get('board_id')} | {info.get('count')} fichier(s)"
        )

    def selected_board_ids():
        return [bid for bid, var in selected_vars.items() if var.get()]

    def set_checkboxes_state(state: str):
        for cb in checkbox_widgets:
            cb.config(state=state)

    def start():
        nonlocal api_key, worker_thread
        if worker_thread and worker_thread.is_alive():
            messagebox.showinfo("Info", "Deja en cours.")
            return

        boards = selected_board_ids()
        if not boards:
            messagebox.showerror("Erreur", "Coche au moins un tableau a traiter.")
            return

        if not api_key:
            api_key = simpledialog.askstring("Cle API Monday", "Colle ta cle API Monday ici :", show="*")
            if not api_key:
                messagebox.showerror("Erreur", "Cle API manquante.")
                return
            api_key = api_key.strip()
            save_api_key(api_key)

        stop_event.clear()
        btn_start.config(state="disabled")
        btn_stop.config(state="normal")
        set_checkboxes_state("disabled")
        progress.start(12)
        ui_set_status("Demarrage...")

        def run_bg():
            try:
                run_documents_watcher(
                    api_key=api_key,
                    save_root=SAVE_ROOT,
                    board_ids=boards,
                    stop_event=stop_event,
                    on_status=lambda m: root.after(0, ui_set_status, m),
                    on_done=lambda info: root.after(0, ui_set_done, info),
                )
            except Exception as e:
                root.after(0, messagebox.showerror, "Erreur", str(e))
            finally:
                def finish():
                    progress.stop()
                    btn_start.config(state="normal")
                    btn_stop.config(state="disabled")
                    set_checkboxes_state("normal")
                    ui_set_status("Arrete.")
                root.after(0, finish)

        worker_thread = threading.Thread(target=run_bg, daemon=True)
        worker_thread.start()

    def stop():
        stop_event.set()
        ui_set_status("Arret demande...")

    def on_close():
        stop_event.set()
        root.destroy()

    lbl = tk.Label(root, text="BM DOCUMENTS CLIENTS - Monday -> Drive", font=("Arial", 13, "bold"))
    lbl.pack(pady=10)

    info = tk.Label(
        root,
        text=(
            f"Groupe: {TARGET_GROUP_TITLE}\n"
            f"Colonne fichier: {FILE_COLUMN_TITLE}\n"
            f"Mises a jour/commentaires: scannes\n"
            f"Galerie de fichiers: NON scannee\n"
            f"Sortie Drive: {SAVE_ROOT}\n"
            f"Fichier brut conserve dans: 00_RECU\n"
            f"Nom final: Type_document_NOM_PRENOM.pdf\n"
            f"Upload Monday: Devis, Mandat MPR, Cadre contribution, Attestation representant unique, Avis impot"
        ),
        justify="left"
    )
    info.pack(pady=4)

    frame = tk.LabelFrame(root, text="Choisis les tableaux a lancer", padx=12, pady=10)
    frame.pack(pady=8, padx=20, fill="x")

    checkbox_widgets = []
    for idx, b in enumerate(BOARD_CONFIGS):
        cb = tk.Checkbutton(
            frame,
            text=f"{b['name']} - {b['id']}",
            variable=selected_vars[b["id"]],
            anchor="w",
            width=45,
        )
        cb.grid(row=idx // 2, column=idx % 2, sticky="w", padx=10, pady=4)
        checkbox_widgets.append(cb)

    btn_select_all = tk.Button(frame, text="Tout cocher", command=lambda: [v.set(True) for v in selected_vars.values()])
    btn_select_all.grid(row=3, column=0, sticky="w", padx=10, pady=8)
    btn_clear = tk.Button(frame, text="Tout decocher", command=lambda: [v.set(False) for v in selected_vars.values()])
    btn_clear.grid(row=3, column=1, sticky="w", padx=10, pady=8)

    progress = ttk.Progressbar(root, mode="indeterminate", length=720)
    progress.pack(pady=10)

    row = tk.Frame(root)
    row.pack(pady=6)

    btn_start = tk.Button(row, text="START DOCUMENTS", width=20, height=2, command=start)
    btn_start.pack(side="left", padx=12)

    btn_stop = tk.Button(row, text="STOP", width=14, height=2, command=stop, state="disabled")
    btn_stop.pack(side="left", padx=12)

    st = tk.Label(root, textvariable=status_var)
    st.pack(pady=8)

    last = tk.Label(root, textvariable=last_done_var, fg="gray")
    last.pack(pady=2)

    note = tk.Label(root, text="Important: ajoute les fichiers dans la colonne Fichier ou dans une Mise a jour, pas dans Galerie de fichiers.", fg="gray")
    note.pack(pady=10)

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
