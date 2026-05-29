# -*- coding: utf-8 -*-

import os
import re
import sys
import ctypes
from pathlib import Path
from dataclasses import dataclass
from collections import Counter
from typing import Optional, List, Dict

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import tkinter.font as tkfont


# Стартовый масштаб интерфейса.
# Потом его можно изменить прямо в форме.
UI_SCALE = 1.5


class SafePath:
    @staticmethod
    def existing_initial_dir(raw: str) -> Path:
        raw = (raw or "").strip()
        if raw:
            path = Path(raw).expanduser()
            if path.is_file():
                return path.parent
            if path.is_dir():
                return path
        return Path.home()


def enable_windows_dpi_awareness():
    """
    Чтобы Tkinter на Windows не выглядел мыльным на 4K/HiDPI.
    На Linux/macOS просто ничего не делает.
    """
    if sys.platform != "win32":
        return

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class RenameItem:
    old_path: Path

    # Прямой путь переименования.
    # Именно сюда будет переименован файл/папка в момент выполнения.
    new_path: Optional[Path]

    # Путь для отображения в столбце "Будет".
    # Он учитывает переименование родительских папок.
    preview_path: Optional[Path]

    kind: str
    status: str
    row_id: Optional[str] = None




class ScaledCheckbutton(ttk.Frame):
    """
    Масштабируемая замена ttk.Checkbutton.

    В обычном ttk.Checkbutton на некоторых системах увеличивается текст,
    но сам квадрат-индикатор остаётся маленьким. Здесь индикатор — это
    текстовый символ, поэтому он масштабируется вместе со шрифтом.
    """
    CHECKED_SYMBOL = "☑"
    UNCHECKED_SYMBOL = "☐"

    def __init__(self, master, text: str, variable: tk.BooleanVar, get_scale, command=None):
        super().__init__(master)

        self.variable = variable
        self.get_scale = get_scale
        self.command = command

        self.box_font = tkfont.Font(font=tkfont.nametofont("TkDefaultFont"))

        self.box_label = ttk.Label(
            self,
            width=2,
            anchor="center",
            cursor="hand2"
        )
        self.box_label.pack(side=tk.LEFT)

        self.text_label = ttk.Label(
            self,
            text=text,
            cursor="hand2"
        )
        self.text_label.pack(side=tk.LEFT)

        for widget in (self, self.box_label, self.text_label):
            widget.bind("<Button-1>", self.toggle)
            widget.bind("<space>", self.toggle)
            widget.bind("<Return>", self.toggle)

        # Чтобы по Tab можно было попасть на чекбокс и нажать пробел.
        try:
            self.configure(takefocus=True)
        except tk.TclError:
            pass

        self._trace_name = self.variable.trace_add("write", self._on_variable_changed)

        self.apply_scale(self.get_scale())
        self.update_visual()

    def _on_variable_changed(self, *args):
        self.update_visual()

    def toggle(self, event=None):
        self.variable.set(not bool(self.variable.get()))

        if callable(self.command):
            self.command()

        return "break"

    def update_visual(self):
        symbol = self.CHECKED_SYMBOL if bool(self.variable.get()) else self.UNCHECKED_SYMBOL
        self.box_label.configure(text=symbol)

    def apply_scale(self, scale: float):
        # Символ должен быть заметно крупнее текста, иначе на 4K он снова
        # воспринимается как мелкий checkbox.
        box_size = max(14, int(round(15 * scale)))
        self.box_font.configure(size=box_size)
        self.box_label.configure(font=self.box_font)
        self.box_label.pack_configure(padx=(0, max(4, int(round(5 * scale)))))

class BatchRenamerApp(tk.Tk):
    def __init__(self):
        super().__init__()

        self.ui_scale = UI_SCALE
        self.font_base_sizes: Dict[str, int] = {}
        self.scaled_checkbuttons: List[ScaledCheckbutton] = []

        self.title("Переименование файлов и папок")

        self.setup_scaling_and_fonts()

        self.geometry(f"{self.scaled(1100)}x{self.scaled(650)}")
        self.minsize(self.scaled(900), self.scaled(500))

        self.folder_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.scale_var = tk.StringVar(value=self.format_scale(self.ui_scale))
        self.folder_info_var = tk.StringVar(
            value="Выберите файл из нужной папки — программа возьмёт его папку и попробует подставить [сайт]."
        )

        self.rename_files_var = tk.BooleanVar(value=True)
        self.rename_dirs_var = tk.BooleanVar(value=True)
        self.recursive_var = tk.BooleanVar(value=True)

        self.plan: List[RenameItem] = []

        self.create_widgets()
        self.setup_copy_paste_support()

    def scaled(self, value: int) -> int:
        return int(round(value * self.ui_scale))

    @staticmethod
    def format_scale(value: float) -> str:
        return f"{value:.2f}".rstrip("0").rstrip(".")

    def setup_scaling_and_fonts(self):
        """
        Увеличение масштаба Tkinter и шрифтов.
        Метод можно вызывать повторно при смене масштаба в форме.
        """
        try:
            self.tk.call("tk", "scaling", self.ui_scale)
        except tk.TclError:
            pass

        font_names = [
            "TkDefaultFont",
            "TkTextFont",
            "TkFixedFont",
            "TkMenuFont",
            "TkHeadingFont",
            "TkCaptionFont",
            "TkSmallCaptionFont",
            "TkIconFont",
            "TkTooltipFont",
        ]

        try:
            if not self.font_base_sizes:
                for font_name in font_names:
                    try:
                        font = tkfont.nametofont(font_name)
                        self.font_base_sizes[font_name] = max(1, abs(int(font.cget("size"))))
                    except tk.TclError:
                        pass

            default_font = tkfont.nametofont("TkDefaultFont")
            family = default_font.cget("family")

            for font_name in font_names:
                try:
                    font = tkfont.nametofont(font_name)
                    base_size = self.font_base_sizes.get(font_name, 9)
                    new_size = max(10, int(round(base_size * self.ui_scale)))
                    font.configure(size=new_size)
                except tk.TclError:
                    pass

            default_size = max(
                10,
                int(round(self.font_base_sizes.get("TkDefaultFont", 9) * self.ui_scale))
            )

            style = ttk.Style(self)

            style.configure(
                "Treeview",
                font=(family, default_size),
                rowheight=self.scaled(28)
            )

            style.configure(
                "Treeview.Heading",
                font=(family, default_size, "bold")
            )

            style.configure(
                "TButton",
                padding=(self.scaled(8), self.scaled(4))
            )

            style.configure(
                "TCheckbutton",
                padding=(self.scaled(4), self.scaled(3))
            )

            style.configure(
                "TLabel",
                padding=(self.scaled(2), self.scaled(1))
            )

        except Exception:
            pass

    def refresh_scaled_widget_sizes(self):
        """
        Обновляет размеры тех элементов, у которых размер был задан числами.
        """
        self.minsize(self.scaled(900), self.scaled(500))

        if hasattr(self, "tree"):
            self.tree.column("num", width=self.scaled(55), minwidth=self.scaled(45))
            self.tree.column("old", width=self.scaled(430), minwidth=self.scaled(250))
            self.tree.column("new", width=self.scaled(430), minwidth=self.scaled(250))
            self.tree.column("kind", width=self.scaled(90), minwidth=self.scaled(70))
            self.tree.column("status", width=self.scaled(210), minwidth=self.scaled(130))

        for checkbox in getattr(self, "scaled_checkbuttons", []):
            checkbox.apply_scale(self.ui_scale)

    def apply_ui_scale(self, event=None):
        raw = (self.scale_var.get() or "").replace(",", ".").strip()

        try:
            new_scale = float(raw)
        except ValueError:
            messagebox.showerror("Ошибка", "Масштаб должен быть числом, например 1.5")
            self.scale_var.set(self.format_scale(self.ui_scale))
            return "break"

        if not 0.75 <= new_scale <= 3.0:
            messagebox.showerror("Ошибка", "Масштаб должен быть от 0.75 до 3.0")
            self.scale_var.set(self.format_scale(self.ui_scale))
            return "break"

        old_scale = self.ui_scale
        if abs(new_scale - old_scale) < 0.0001:
            self.scale_var.set(self.format_scale(self.ui_scale))
            return "break"

        old_width = max(self.winfo_width(), self.scaled(900))
        old_height = max(self.winfo_height(), self.scaled(500))
        ratio = new_scale / old_scale if old_scale else 1.0

        self.ui_scale = new_scale
        self.scale_var.set(self.format_scale(self.ui_scale))

        self.setup_scaling_and_fonts()
        self.refresh_scaled_widget_sizes()
        self.update_idletasks()

        new_width = max(self.scaled(900), int(round(old_width * ratio)))
        new_height = max(self.scaled(500), int(round(old_height * ratio)))
        self.geometry(f"{new_width}x{new_height}")

        return "break"


    def create_scaled_checkbutton(self, parent, text: str, variable: tk.BooleanVar) -> ScaledCheckbutton:
        widget = ScaledCheckbutton(
            parent,
            text=text,
            variable=variable,
            get_scale=lambda: self.ui_scale
        )
        self.scaled_checkbuttons.append(widget)
        return widget

    def create_widgets(self):
        root = ttk.Frame(self, padding=self.scaled(10))
        root.pack(fill=tk.BOTH, expand=True)

        # Папка / файл-пример
        folder_frame = ttk.Frame(root)
        folder_frame.pack(fill=tk.X, pady=(0, self.scaled(8)))

        ttk.Label(folder_frame, text="Папка:").pack(side=tk.LEFT)

        folder_entry = ttk.Entry(folder_frame, textvariable=self.folder_var)
        folder_entry.pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
            padx=self.scaled(8)
        )

        ttk.Button(
            folder_frame,
            text="Выбрать файл...",
            command=self.choose_file
        ).pack(side=tk.LEFT)

        ttk.Button(
            folder_frame,
            text="Папку...",
            command=self.choose_folder
        ).pack(side=tk.LEFT, padx=(self.scaled(6), 0))

        ttk.Label(
            root,
            textvariable=self.folder_info_var,
            foreground="gray"
        ).pack(fill=tk.X, pady=(0, self.scaled(8)))

        # Поля замены
        replace_frame = ttk.Frame(root)
        replace_frame.pack(fill=tk.X, pady=(0, self.scaled(8)))

        ttk.Label(replace_frame, text="Что заменять:").grid(
            row=0,
            column=0,
            sticky="w"
        )

        ttk.Entry(
            replace_frame,
            textvariable=self.search_var,
            width=35
        ).grid(
            row=0,
            column=1,
            sticky="ew",
            padx=(self.scaled(8), self.scaled(20))
        )

        ttk.Label(replace_frame, text="На что заменить:").grid(
            row=0,
            column=2,
            sticky="w"
        )

        ttk.Entry(
            replace_frame,
            textvariable=self.replace_var,
            width=35
        ).grid(
            row=0,
            column=3,
            sticky="ew",
            padx=(self.scaled(8), 0)
        )

        replace_frame.columnconfigure(1, weight=1)
        replace_frame.columnconfigure(3, weight=1)

        # Опции
        options_frame = ttk.Frame(root)
        options_frame.pack(fill=tk.X, pady=(0, self.scaled(8)))

        self.create_scaled_checkbutton(
            options_frame,
            text="Переименовывать файлы",
            variable=self.rename_files_var
        ).pack(side=tk.LEFT, padx=(0, self.scaled(20)))

        self.create_scaled_checkbutton(
            options_frame,
            text="Переименовывать папки",
            variable=self.rename_dirs_var
        ).pack(side=tk.LEFT, padx=(0, self.scaled(20)))

        self.create_scaled_checkbutton(
            options_frame,
            text="Искать во вложенных папках",
            variable=self.recursive_var
        ).pack(side=tk.LEFT)

        scale_frame = ttk.Frame(options_frame)
        scale_frame.pack(side=tk.RIGHT)

        ttk.Label(scale_frame, text="Масштаб:").pack(side=tk.LEFT, padx=(0, self.scaled(6)))

        self.scale_combo = ttk.Combobox(
            scale_frame,
            textvariable=self.scale_var,
            values=("1", "1.25", "1.5", "1.75", "2", "2.25", "2.5"),
            width=6,
            state="normal"
        )
        self.scale_combo.pack(side=tk.LEFT)
        self.scale_combo.bind("<<ComboboxSelected>>", self.apply_ui_scale)
        self.scale_combo.bind("<Return>", self.apply_ui_scale)
        self.scale_combo.bind("<FocusOut>", self.apply_ui_scale)

        # Кнопки
        buttons_frame = ttk.Frame(root)
        buttons_frame.pack(fill=tk.X, pady=(0, self.scaled(8)))

        ttk.Button(
            buttons_frame,
            text="Запуск",
            command=self.build_preview
        ).pack(side=tk.LEFT)

        self.apply_button = ttk.Button(
            buttons_frame,
            text="Применить",
            command=self.apply_renaming,
            state=tk.DISABLED
        )
        self.apply_button.pack(side=tk.LEFT, padx=self.scaled(8))

        ttk.Button(
            buttons_frame,
            text="Очистить список",
            command=self.clear_table
        ).pack(side=tk.LEFT)

        # Таблица
        table_frame = ttk.Frame(root)
        table_frame.pack(fill=tk.BOTH, expand=True)

        columns = ("num", "old", "new", "kind", "status")

        self.tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            selectmode="browse"
        )

        self.tree.heading("num", text="№")
        self.tree.heading("old", text="Было")
        self.tree.heading("new", text="Будет")
        self.tree.heading("kind", text="Тип")
        self.tree.heading("status", text="Статус")

        self.tree.column(
            "num",
            width=self.scaled(55),
            minwidth=self.scaled(45),
            anchor="center",
            stretch=False
        )

        self.tree.column(
            "old",
            width=self.scaled(430),
            minwidth=self.scaled(250),
            anchor="w"
        )

        self.tree.column(
            "new",
            width=self.scaled(430),
            minwidth=self.scaled(250),
            anchor="w"
        )

        self.tree.column(
            "kind",
            width=self.scaled(90),
            minwidth=self.scaled(70),
            anchor="center",
            stretch=False
        )

        self.tree.column(
            "status",
            width=self.scaled(210),
            minwidth=self.scaled(130),
            anchor="w",
            stretch=False
        )

        y_scroll = ttk.Scrollbar(
            table_frame,
            orient=tk.VERTICAL,
            command=self.tree.yview
        )

        x_scroll = ttk.Scrollbar(
            table_frame,
            orient=tk.HORIZONTAL,
            command=self.tree.xview
        )

        self.tree.configure(
            yscrollcommand=y_scroll.set,
            xscrollcommand=x_scroll.set
        )

        self.tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")

        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        hint = (
            "Пример: Что заменять = [site.com]  |  "
            "На что заменить = пусто или пробел — удалить. "
            "Кнопка «Выбрать файл...» нужна только для удобного выбора папки по любому файлу внутри неё."
        )

        ttk.Label(root, text=hint).pack(
            fill=tk.X,
            pady=(self.scaled(8), 0)
        )

    def choose_file(self):
        initial_dir = SafePath.existing_initial_dir(self.folder_var.get())
        filename = filedialog.askopenfilename(
            title="Выберите любой файл из нужной папки",
            initialdir=str(initial_dir),
            filetypes=(("Все файлы", "*.*"),)
        )

        if not filename:
            return

        selected_file = Path(filename)
        folder = selected_file.parent
        self.folder_var.set(str(folder))

        suggestion = self.suggest_search_text(selected_file.name)
        if suggestion and self.search_var.get().strip() == "":
            self.search_var.set(suggestion)

        self.update_folder_info(folder, selected_file=selected_file, suggestion=suggestion)

    def choose_folder(self):
        initial_dir = SafePath.existing_initial_dir(self.folder_var.get())
        folder = filedialog.askdirectory(
            title="Выберите папку",
            initialdir=str(initial_dir)
        )

        if folder:
            folder_path = Path(folder)
            self.folder_var.set(str(folder_path))
            self.update_folder_info(folder_path)

    def update_folder_info(
        self,
        folder: Path,
        selected_file: Optional[Path] = None,
        suggestion: str = ""
    ):
        try:
            files_count = 0
            dirs_count = 0

            for child in folder.iterdir():
                if child.is_file():
                    files_count += 1
                elif child.is_dir():
                    dirs_count += 1

            parts = [f"В выбранной папке: файлов {files_count}, папок {dirs_count}."]

            if selected_file is not None:
                parts.append(f"Выбран файл: {selected_file.name}")

            if suggestion:
                if self.search_var.get() == suggestion:
                    parts.append(f"В поле поиска подставлено: {suggestion}")
                else:
                    parts.append(f"Подсказка из имени файла: {suggestion}")

            self.folder_info_var.set(" ".join(parts))

        except OSError as exc:
            self.folder_info_var.set(f"Не удалось прочитать выбранную папку: {exc}")

    @staticmethod
    def suggest_search_text(file_name: str) -> str:
        """
        Пытается вытащить паразитный сайт в квадратных скобках из имени файла.
        Возвращает вариант с пробелом после скобки, если он есть в начале имени:
            "[site] film.mp4" -> "[site] "
        А make_new_name всё равно удалит и вариант без пробела на конце имени.
        """
        start_match = re.match(r"^\s*(\[[^\[\]]{1,200}\][ \t]*)", file_name)
        if start_match:
            return start_match.group(1)

        any_match = re.search(r"(\[[^\[\]]{1,200}\][ \t]*)", file_name)
        if any_match:
            return any_match.group(1)

        return ""

    def clear_table(self):
        self.tree.delete(*self.tree.get_children())
        self.plan.clear()
        self.apply_button.config(state=tk.DISABLED)

    def get_replacement_text(self) -> str:
        """
        Если поле пустое или содержит только пробелы — удаляем найденный текст.
        """
        replacement = self.replace_var.get()

        if replacement.strip() == "":
            return ""

        return replacement

    def setup_copy_paste_support(self):
        """
        Нормальные Ctrl+C / Ctrl+V / Ctrl+X / Ctrl+A для полей ввода.

        Исправляет ситуацию, когда на русской раскладке Tkinter не понимает
        стандартные сочетания клавиш. Также добавляет контекстное меню
        правой кнопкой мыши.
        """
        self.attach_text_helpers_recursive(self)

    def attach_text_helpers_recursive(self, widget):
        for child in widget.winfo_children():
            self.attach_text_helpers(child)
            self.attach_text_helpers_recursive(child)

    def attach_text_helpers(self, widget):
        try:
            widget_class = widget.winfo_class()
        except tk.TclError:
            return

        if widget_class not in {"Entry", "TEntry", "Text", "TCombobox"}:
            return

        # Виджетный bind с return "break" срабатывает раньше стандартного
        # class-bind Tkinter. Поэтому вставка/копирование не дублируются.
        widget.bind("<Control-KeyPress>", self.handle_text_ctrl_keypress)
        widget.bind("<Control-Shift-KeyPress>", self.handle_text_ctrl_keypress)
        widget.bind("<Button-3>", self.show_text_context_menu)

        # На некоторых системах/тачпадах контекстное меню приходит как Button-2.
        widget.bind("<Button-2>", self.show_text_context_menu)

        # macOS: привычная клавиша Command.
        if sys.platform == "darwin":
            widget.bind("<Command-KeyPress>", self.handle_text_ctrl_keypress)

    def handle_text_ctrl_keypress(self, event):
        action = self.get_text_shortcut_action(event)

        if action is None:
            return None

        widget = event.widget

        if action == "copy":
            widget.event_generate("<<Copy>>")
        elif action == "paste":
            widget.event_generate("<<Paste>>")
        elif action == "cut":
            widget.event_generate("<<Cut>>")
        elif action == "select_all":
            self.select_all_text(widget)

        return "break"

    @staticmethod
    def get_text_shortcut_action(event) -> Optional[str]:
        keysym = (getattr(event, "keysym", "") or "").lower()
        char = (getattr(event, "char", "") or "").lower()
        keycode = getattr(event, "keycode", None)

        # Латиница + русская раскладка:
        # C = С, V = М, X = Ч, A = Ф.
        copy_keys = {"c", "с", "cyrillic_es"}
        paste_keys = {"v", "м", "cyrillic_em"}
        cut_keys = {"x", "ч", "cyrillic_che"}
        select_all_keys = {"a", "ф", "cyrillic_ef"}

        if keysym in copy_keys or char in copy_keys:
            return "copy"

        if keysym in paste_keys or char in paste_keys:
            return "paste"

        if keysym in cut_keys or char in cut_keys:
            return "cut"

        if keysym in select_all_keys or char in select_all_keys:
            return "select_all"

        # На Windows keycode обычно соответствует виртуальным кодам клавиш
        # и не зависит от текущей раскладки.
        if sys.platform == "win32":
            if keycode == 67:
                return "copy"
            if keycode == 86:
                return "paste"
            if keycode == 88:
                return "cut"
            if keycode == 65:
                return "select_all"

        return None

    def show_text_context_menu(self, event):
        widget = event.widget

        try:
            widget.focus_set()
        except tk.TclError:
            return None

        menu = tk.Menu(self, tearoff=0)

        menu.add_command(
            label="Вырезать",
            command=lambda: widget.event_generate("<<Cut>>")
        )
        menu.add_command(
            label="Копировать",
            command=lambda: widget.event_generate("<<Copy>>")
        )
        menu.add_command(
            label="Вставить",
            command=lambda: widget.event_generate("<<Paste>>")
        )
        menu.add_separator()
        menu.add_command(
            label="Выделить всё",
            command=lambda: self.select_all_text(widget)
        )

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

        return "break"

    @staticmethod
    def select_all_text(widget):
        try:
            widget_class = widget.winfo_class()

            if widget_class in {"Entry", "TEntry", "TCombobox"}:
                widget.selection_range(0, tk.END)
                widget.icursor(tk.END)
            elif widget_class == "Text":
                widget.tag_add("sel", "1.0", "end-1c")
                widget.mark_set("insert", "end-1c")

        except tk.TclError:
            pass

    def make_new_name(
        self,
        old_name: str,
        search_text: str,
        replacement: str
    ) -> str:
        """
        Делает новое имя.

        Поиск идёт по имени файла/папки целиком, а не только в начале.
        Поэтому будут заменены все вхождения паразитного текста:
            "[site] Фильм [site].mp4" -> "Фильм.mp4"

        Если пользователь ввёл "[site.com] " с пробелом, а в конце имени
        стоит просто "[site.com]" без пробела, используется два варианта:
        точный текст и текст без пробелов по краям.

        Замена делается одним regex-проходом по экранированным вариантам.
        Это важно, чтобы результат замены случайно не обрабатывался повторно.
        """
        variants = []

        if search_text:
            variants.append(search_text)

        stripped_search_text = search_text.strip()

        if stripped_search_text and stripped_search_text not in variants:
            variants.append(stripped_search_text)

        # Сначала длинные варианты: "[site] " должен победить "[site]".
        variants.sort(key=len, reverse=True)

        if not variants:
            return old_name

        pattern = re.compile("|".join(re.escape(variant) for variant in variants))

        # Важно: чистку пробелов делаем только если паразитный текст реально найден.
        # Иначе файлы без сайта, но с двойными/краевыми пробелами, попадали в список
        # переименования, хотя пользователь искал не пробелы, а конкретный сайт.
        if not pattern.search(old_name):
            return old_name

        new_name = pattern.sub(lambda match: replacement, old_name)

        if replacement == "":
            new_name = self.cleanup_name_after_delete(new_name)

        return new_name

    @staticmethod
    def cleanup_name_after_delete(name: str) -> str:
        """
        Чистит типичные хвосты после удаления сайта.

        Например:
            "[site] Фильм [site].mp4"
        станет:
            "Фильм.mp4"
        """
        name = re.sub(r"[ \t]{2,}", " ", name)
        name = re.sub(r"[ \t]+\.", ".", name)
        name = name.strip(" \t")

        return name

    def build_preview(self):
        self.clear_table()

        folder = self.folder_var.get().strip()
        search_text = self.search_var.get()

        if not folder:
            messagebox.showerror("Ошибка", "Выберите папку или любой файл из нужной папки.")
            return

        root_path = Path(folder).expanduser().resolve()

        if not root_path.exists() or not root_path.is_dir():
            messagebox.showerror("Ошибка", "Выбранная папка не существует.")
            return

        self.update_folder_info(root_path)

        if search_text.strip() == "":
            messagebox.showerror(
                "Ошибка",
                "Поле «Что заменять» не должно быть пустым."
            )
            return

        if not self.rename_files_var.get() and not self.rename_dirs_var.get():
            messagebox.showerror(
                "Ошибка",
                "Выберите файлы, папки или оба варианта."
            )
            return

        replacement = self.get_replacement_text()

        items: List[RenameItem] = []

        def add_item(path: Path, kind: str):
            old_name = path.name
            new_name = self.make_new_name(old_name, search_text, replacement)

            if new_name == old_name:
                return

            status = self.validate_new_name(new_name)

            new_path = None

            if status == "готово":
                try:
                    new_path = path.with_name(new_name)
                except ValueError as exc:
                    status = f"ошибка имени: {exc}"

            items.append(
                RenameItem(
                    old_path=path,
                    new_path=new_path,
                    preview_path=None,
                    kind=kind,
                    status=status
                )
            )

        # Сканирование
        if self.recursive_var.get():
            for current_dir, dirs, files in os.walk(root_path):
                current = Path(current_dir)

                if self.rename_dirs_var.get():
                    for dirname in dirs:
                        add_item(current / dirname, "папка")

                if self.rename_files_var.get():
                    for filename in files:
                        add_item(current / filename, "файл")
        else:
            for child in root_path.iterdir():
                if child.is_file() and self.rename_files_var.get():
                    add_item(child, "файл")
                elif child.is_dir() and self.rename_dirs_var.get():
                    add_item(child, "папка")

        if not items:
            messagebox.showinfo("Готово", "Совпадений не найдено.")
            return

        self.mark_conflicts(items)

        # В столбце "Будет" считаем итоговый путь целиком,
        # включая уже запланированное переименование родительских папок.
        self.build_preview_paths(root_path, items)

        # Для удобства отображаем отсортированно по старому пути
        items.sort(key=lambda item: str(item.old_path).lower())

        self.plan = items

        for index, item in enumerate(self.plan, start=1):
            old_display = self.relative_display(root_path, item.old_path)

            if item.preview_path is not None:
                new_display = self.relative_display(root_path, item.preview_path)
            elif item.new_path is not None:
                new_display = self.relative_display(root_path, item.new_path)
            else:
                new_display = "нельзя построить новое имя"

            row_id = self.tree.insert(
                "",
                tk.END,
                values=(
                    index,
                    old_display,
                    new_display,
                    item.kind,
                    item.status
                )
            )

            item.row_id = row_id

        has_ready_items = any(item.status == "готово" for item in self.plan)
        self.apply_button.config(
            state=tk.NORMAL if has_ready_items else tk.DISABLED
        )

    def build_preview_paths(self, root_path: Path, items: List[RenameItem]):
        """
        Строит правильный путь для столбца "Будет".

        Пример:
            [site] Сериал/[site] Серия 01.mp4
        станет:
            Сериал/Серия 01.mp4
        """
        rename_map: Dict[str, str] = {}

        for item in items:
            if item.status == "готово" and item.new_path is not None:
                rename_map[self.path_key(item.old_path)] = item.new_path.name

        for item in items:
            if item.status == "готово":
                item.preview_path = self.apply_preview_renames(
                    root_path,
                    item.old_path,
                    rename_map
                )
            else:
                # Для конфликтных/ошибочных строк показываем хотя бы прямой
                # предполагаемый результат, если его удалось построить.
                item.preview_path = item.new_path

    def apply_preview_renames(
        self,
        root_path: Path,
        original_path: Path,
        rename_map: Dict[str, str]
    ) -> Path:
        """
        Берёт исходный путь и заменяет в нём все части пути,
        которые попали в план переименования.

        Работает именно для предпросмотра.
        Реальное переименование выполняется отдельно.
        """
        try:
            relative_parts = original_path.relative_to(root_path).parts
        except ValueError:
            return original_path

        current_old_path = root_path
        new_parts = []

        for part in relative_parts:
            current_old_path = current_old_path / part

            renamed_part = rename_map.get(
                self.path_key(current_old_path),
                part
            )

            new_parts.append(renamed_part)

        return root_path.joinpath(*new_parts)

    def validate_new_name(self, name: str) -> str:
        if name == "":
            return "ошибка: имя станет пустым"

        if name in {".", ".."}:
            return "ошибка: недопустимое имя"

        if "\0" in name:
            return "ошибка: нулевой символ"

        # Нельзя, чтобы замена превратила имя в путь.
        if "/" in name or "\\" in name:
            return "ошибка: в имени есть / или \\"

        # Проверка для Windows.
        if os.name == "nt":
            forbidden_chars = '<>:"|?*'

            if any(ch in name for ch in forbidden_chars):
                return "ошибка: запрещённый символ Windows"

            reserved = {
                "CON", "PRN", "AUX", "NUL",
                "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
                "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
            }

            base = name.rstrip(" .").split(".")[0].upper()

            if base in reserved:
                return "ошибка: зарезервированное имя Windows"

            if name.endswith(" ") or name.endswith("."):
                return "ошибка: имя заканчивается пробелом или точкой"

        return "готово"

    def mark_conflicts(self, items: List[RenameItem]):
        valid_items = [
            item for item in items
            if item.status == "готово" and item.new_path is not None
        ]

        target_keys = [
            self.path_key(item.new_path)
            for item in valid_items
        ]

        target_counter = Counter(target_keys)

        for item in valid_items:
            old_key = self.path_key(item.old_path)
            new_key = self.path_key(item.new_path)

            if target_counter[new_key] > 1:
                item.status = "конфликт: одинаковый результат"
                continue

            # Если файл/папка с таким именем уже существует — не трогаем.
            if item.new_path.exists() and new_key != old_key:
                item.status = "конфликт: уже существует"

    def apply_renaming(self):
        ready_items = [
            item for item in self.plan
            if item.status == "готово" and item.new_path is not None
        ]

        if not ready_items:
            messagebox.showinfo(
                "Нет действий",
                "Нет элементов со статусом «готово»."
            )
            return

        answer = messagebox.askyesno(
            "Подтверждение",
            f"Будет переименовано: {len(ready_items)}.\n\nПродолжить?"
        )

        if not answer:
            return

        # Важно:
        # переименовываем от самых вложенных путей к верхним.
        # Так файлы внутри папок не потеряют путь, если сама папка тоже переименовывается.
        ready_items.sort(
            key=lambda item: len(item.old_path.parts),
            reverse=True
        )

        renamed_count = 0
        error_count = 0

        for item in ready_items:
            try:
                if not item.old_path.exists():
                    item.status = "ошибка: не найден"
                    error_count += 1
                    self.update_row_status(item)
                    continue

                old_key = self.path_key(item.old_path)
                new_key = self.path_key(item.new_path)

                if item.new_path.exists() and new_key != old_key:
                    item.status = "конфликт: уже существует"
                    error_count += 1
                    self.update_row_status(item)
                    continue

                item.old_path.rename(item.new_path)

                item.status = "переименовано"
                renamed_count += 1
                self.update_row_status(item)

            except PermissionError:
                item.status = "ошибка: нет доступа"
                error_count += 1
                self.update_row_status(item)

            except OSError as exc:
                item.status = f"ошибка: {exc}"
                error_count += 1
                self.update_row_status(item)

        self.apply_button.config(state=tk.DISABLED)

        messagebox.showinfo(
            "Готово",
            f"Переименовано: {renamed_count}\nОшибок/конфликтов: {error_count}"
        )

    def update_row_status(self, item: RenameItem):
        if not item.row_id:
            return

        values = list(self.tree.item(item.row_id, "values"))
        values[4] = item.status
        self.tree.item(item.row_id, values=values)

    @staticmethod
    def path_key(path: Path) -> str:
        """
        Нормализованный ключ пути для проверки конфликтов.
        На Windows учитывает регистронезависимость.
        """
        return os.path.normcase(os.path.abspath(str(path)))

    @staticmethod
    def relative_display(root_path: Path, path: Path) -> str:
        try:
            return str(path.relative_to(root_path))
        except ValueError:
            return str(path)


if __name__ == "__main__":
    enable_windows_dpi_awareness()

    app = BatchRenamerApp()
    app.mainloop()
