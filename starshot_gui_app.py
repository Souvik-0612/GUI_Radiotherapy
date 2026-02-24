"""
Starshot GUI Application (Tkinter)

Requirements (install with pip):
- pylinac
- matplotlib
- pydicom
- numpy

Optional (for drag-and-drop support):
- tkinterdnd2

Example:
    pip install pylinac matplotlib pydicom numpy tkinterdnd2
"""

from __future__ import annotations

import os
import threading
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib

# Force TkAgg backend for embedding Matplotlib figures in Tkinter.
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# Optional drag-and-drop support.
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore

    TKDND_AVAILABLE = True
except Exception:
    DND_FILES = None
    TkinterDnD = None
    TKDND_AVAILABLE = False

# Main analysis dependency.
try:
    from pylinac import Starshot

    PYLINAC_IMPORT_ERROR = None
except Exception as err:  # Import error is handled gracefully in the UI.
    Starshot = None  # type: ignore
    PYLINAC_IMPORT_ERROR = err


class StarshotGUI:
    """Desktop GUI app for pylinac Starshot analysis."""

    def __init__(self, root: tk.Tk, drag_drop_enabled: bool = False) -> None:
        self.root = root
        self.drag_drop_enabled = drag_drop_enabled

        self.root.title("Starshot Analysis - Medical Physics")
        self.root.geometry("1200x780")
        self.root.minsize(1000, 680)

        # App state.
        self.current_image_path: str | None = None
        self.starshot_obj = None
        self.current_figure = None
        self.canvas: FigureCanvasTkAgg | None = None
        self.analysis_running = False

        # Tkinter variables.
        self.image_var = tk.StringVar()
        self.sid_var = tk.StringVar(value="1000")
        self.radius_var = tk.StringVar(value="0.5")
        self.tolerance_var = tk.StringVar(value="0.8")
        self.status_var = tk.StringVar(value="Select an image and click Analyze.")

        self._configure_style()
        self._build_ui()
        self._configure_drag_and_drop()

    def _configure_style(self) -> None:
        """Apply a clean, professional style suitable for a medical workflow."""
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("TLabel", font=("Helvetica", 11))
        style.configure("Header.TLabel", font=("Helvetica", 15, "bold"))
        style.configure("TButton", font=("Helvetica", 11), padding=6)
        style.configure("TEntry", padding=4)
        style.configure("TLabelframe.Label", font=("Helvetica", 11, "bold"))

    def _build_ui(self) -> None:
        """Create all GUI widgets and layout."""
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=1)

        header = ttk.Frame(self.root, padding=(12, 10))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ttk.Label(header, text="Starshot Analysis", style="Header.TLabel").grid(
            row=0, column=0, sticky="w"
        )

        if PYLINAC_IMPORT_ERROR is not None:
            ttk.Label(
                header,
                text="pylinac not available. Install requirements before analysis.",
                foreground="red",
            ).grid(row=1, column=0, sticky="w", pady=(4, 0))

        # Main split layout: left controls/results, right image view.
        main = ttk.Frame(self.root, padding=(12, 0, 12, 12))
        main.grid(row=1, column=0, sticky="nsew")
        main.grid_columnconfigure(0, weight=0)
        main.grid_columnconfigure(1, weight=1)
        main.grid_rowconfigure(0, weight=1)

        left_panel = ttk.Frame(main)
        left_panel.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        left_panel.grid_columnconfigure(0, weight=1)

        self._build_controls(left_panel)
        self._build_results(left_panel)

        self._build_plot_panel(main)

    def _build_controls(self, parent: ttk.Frame) -> None:
        """Build analysis controls (file/path and Starshot parameters)."""
        control_frame = ttk.LabelFrame(parent, text="Analysis Controls", padding=12)
        control_frame.grid(row=0, column=0, sticky="ew")
        control_frame.grid_columnconfigure(1, weight=1)

        ttk.Label(control_frame, text="Image file:").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )
        self.image_entry = ttk.Entry(control_frame, textvariable=self.image_var, width=38)
        self.image_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8), padx=(6, 6))

        self.browse_button = ttk.Button(
            control_frame, text="Browse", command=self.browse_image
        )
        self.browse_button.grid(row=0, column=2, sticky="ew", pady=(0, 8))

        ttk.Label(control_frame, text="SID (mm):").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(control_frame, textvariable=self.sid_var, width=12).grid(
            row=1, column=1, sticky="w", padx=(6, 0), pady=6
        )

        ttk.Label(control_frame, text="Radius:").grid(row=2, column=0, sticky="w", pady=6)
        ttk.Entry(control_frame, textvariable=self.radius_var, width=12).grid(
            row=2, column=1, sticky="w", padx=(6, 0), pady=6
        )

        ttk.Label(control_frame, text="Tolerance (mm):").grid(
            row=3, column=0, sticky="w", pady=6
        )
        ttk.Entry(control_frame, textvariable=self.tolerance_var, width=12).grid(
            row=3, column=1, sticky="w", padx=(6, 0), pady=6
        )

        button_bar = ttk.Frame(control_frame)
        button_bar.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        button_bar.grid_columnconfigure((0, 1, 2), weight=1)

        self.analyze_button = ttk.Button(
            button_bar, text="Analyze", command=self.start_analysis
        )
        self.analyze_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.export_button = ttk.Button(
            button_bar, text="Export PDF", command=self.export_pdf, state="disabled"
        )
        self.export_button.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.reset_button = ttk.Button(button_bar, text="Reset", command=self.reset_view)
        self.reset_button.grid(row=0, column=2, sticky="ew")

        # Bonus: progress indicator for long analyses.
        self.progress = ttk.Progressbar(control_frame, mode="indeterminate")
        self.progress.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 2))

        ttk.Label(control_frame, textvariable=self.status_var).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(6, 0)
        )

    def _build_results(self, parent: ttk.Frame) -> None:
        """Build a scrollable text box for numerical output/results."""
        results_frame = ttk.LabelFrame(parent, text="Numerical Results", padding=8)
        results_frame.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        parent.grid_rowconfigure(1, weight=1)

        self.results_text = tk.Text(
            results_frame,
            wrap="word",
            width=44,
            height=24,
            font=("Menlo", 10),
        )
        self.results_text.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(
            results_frame, orient="vertical", command=self.results_text.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.results_text.configure(yscrollcommand=scrollbar.set)

        results_frame.grid_columnconfigure(0, weight=1)
        results_frame.grid_rowconfigure(0, weight=1)

        self.results_text.insert(
            "1.0",
            "Results will appear here after analysis.\n\n"
            "Supported inputs: TIFF and DICOM images.",
        )

    def _build_plot_panel(self, parent: ttk.Frame) -> None:
        """Build the right-side panel for embedded analyzed image display."""
        plot_frame = ttk.LabelFrame(parent, text="Analyzed Image", padding=8)
        plot_frame.grid(row=0, column=1, sticky="nsew")
        plot_frame.grid_rowconfigure(0, weight=1)
        plot_frame.grid_columnconfigure(0, weight=1)

        self.plot_container = ttk.Frame(plot_frame)
        self.plot_container.grid(row=0, column=0, sticky="nsew")

        self.plot_placeholder = ttk.Label(
            self.plot_container,
            text="Analyzed image will be shown here.",
            anchor="center",
        )
        self.plot_placeholder.place(relx=0.5, rely=0.5, anchor="center")

    def _configure_drag_and_drop(self) -> None:
        """Enable optional file drag-and-drop if tkinterdnd2 is available."""
        if not self.drag_drop_enabled:
            self.status_var.set(
                "Select an image and click Analyze. (Install tkinterdnd2 for drag-and-drop)"
            )
            return

        try:
            # Accept drops on both root and image entry for usability.
            for widget in (self.root, self.image_entry):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop_file)
            self.status_var.set("Ready. Drag-and-drop enabled.")
        except Exception:
            self.status_var.set("Ready. Drag-and-drop setup failed; use Browse.")

    def _on_drop_file(self, event: tk.Event) -> None:
        """Handle dropped file paths and update image input."""
        try:
            files = self.root.tk.splitlist(event.data)
            if not files:
                return
            dropped_path = files[0]
            self.set_image_path(dropped_path)
        except Exception:
            messagebox.showerror("Drop Error", "Could not process dropped file.")

    def browse_image(self) -> None:
        """Open file dialog and let user choose TIFF or DICOM image."""
        file_path = filedialog.askopenfilename(
            title="Select Starshot Image",
            filetypes=[
                ("Image files", "*.tif *.tiff *.dcm"),
                ("TIFF", "*.tif *.tiff"),
                ("DICOM", "*.dcm"),
                ("All files", "*.*"),
            ],
        )
        if file_path:
            self.set_image_path(file_path)

    def set_image_path(self, file_path: str) -> None:
        """Set image path in state and entry field."""
        normalized = os.path.abspath(file_path)
        self.current_image_path = normalized
        self.image_var.set(normalized)
        self.status_var.set("Image selected. Ready to analyze.")

    def _validate_inputs(self) -> tuple[str, float, float, float]:
        """Validate and return all user inputs with numeric conversions."""
        image_path = self.image_var.get().strip()
        if not image_path:
            raise ValueError("Please select an image file.")
        if not os.path.isfile(image_path):
            raise ValueError("Selected image file does not exist.")

        sid = float(self.sid_var.get().strip())
        radius = float(self.radius_var.get().strip())
        tolerance = float(self.tolerance_var.get().strip())

        if sid <= 0:
            raise ValueError("SID must be greater than 0.")
        if radius <= 0:
            raise ValueError("Radius must be greater than 0.")
        if tolerance <= 0:
            raise ValueError("Tolerance must be greater than 0.")

        return image_path, sid, radius, tolerance

    def start_analysis(self) -> None:
        """Start Starshot analysis in a background thread."""
        if self.analysis_running:
            return

        if Starshot is None:
            messagebox.showerror(
                "Missing Dependency",
                f"pylinac could not be imported:\n{PYLINAC_IMPORT_ERROR}\n\n"
                "Install requirements and restart the app.",
            )
            return

        try:
            image_path, sid, radius, tolerance = self._validate_inputs()
        except Exception as err:
            messagebox.showerror("Invalid Input", str(err))
            return

        self.analysis_running = True
        self._set_controls_enabled(False)
        self.progress.start(10)
        self.status_var.set("Running Starshot analysis...")

        worker = threading.Thread(
            target=self._run_analysis_worker,
            args=(image_path, sid, radius, tolerance),
            daemon=True,
        )
        worker.start()

    def _run_analysis_worker(
        self, image_path: str, sid: float, radius: float, tolerance: float
    ) -> None:
        """Worker thread: run pylinac analysis and callback UI safely."""
        try:
            star = Starshot(image_path, sid=sid)
            star.analyze(radius=radius, tolerance=tolerance)
            result_text = str(star.results())
            self.root.after(0, self._on_analysis_success, star, result_text)
        except Exception as err:
            tb = traceback.format_exc()
            self.root.after(0, self._on_analysis_failure, err, tb)

    def _on_analysis_success(self, star, result_text: str) -> None:
        """UI-thread callback for successful analysis."""
        self.starshot_obj = star

        self.results_text.delete("1.0", tk.END)
        self.results_text.insert(tk.END, result_text)

        self._display_analyzed_image()

        self.progress.stop()
        self.analysis_running = False
        self._set_controls_enabled(True)
        self.export_button.configure(state="normal")
        self.status_var.set("Analysis complete.")

    def _on_analysis_failure(self, err: Exception, tb: str) -> None:
        """UI-thread callback for failed analysis with error popup."""
        self.progress.stop()
        self.analysis_running = False
        self._set_controls_enabled(True)
        self.status_var.set("Analysis failed.")

        messagebox.showerror(
            "Analysis Error",
            f"Starshot analysis failed:\n{err}\n\nDetails:\n{tb}",
        )

    def _display_analyzed_image(self) -> None:
        """Render pylinac analyzed image and embed it inside Tkinter."""
        if self.starshot_obj is None:
            return

        # Remove previous canvas, if any.
        if self.canvas is not None:
            self.canvas.get_tk_widget().destroy()
            self.canvas = None

        self.plot_placeholder.place_forget()

        # Let pylinac draw the analyzed image to a Matplotlib figure.
        plt.close("all")
        self.starshot_obj.plot_analyzed_image(show=False)
        self.current_figure = plt.gcf()

        self.canvas = FigureCanvasTkAgg(self.current_figure, master=self.plot_container)
        self.canvas.draw()
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def export_pdf(self) -> None:
        """Export pylinac PDF report to a user-selected file path."""
        if self.starshot_obj is None:
            messagebox.showwarning(
                "No Analysis", "Run analysis before exporting a PDF report."
            )
            return

        file_path = filedialog.asksaveasfilename(
            title="Save Starshot PDF Report",
            defaultextension=".pdf",
            filetypes=[("PDF", "*.pdf")],
            initialfile="StarshotAnalysisReport.pdf",
        )
        if not file_path:
            return

        try:
            self.starshot_obj.publish_pdf(file_path)
            self.status_var.set("PDF report exported successfully.")
            messagebox.showinfo("Export Complete", f"PDF report saved to:\n{file_path}")
        except Exception as err:
            messagebox.showerror("Export Error", f"Could not export PDF:\n{err}")

    def reset_view(self) -> None:
        """Reset state, fields, plot, and results area to defaults."""
        if self.analysis_running:
            messagebox.showinfo("Please wait", "Analysis is still running.")
            return

        self.current_image_path = None
        self.starshot_obj = None

        self.image_var.set("")
        self.sid_var.set("1000")
        self.radius_var.set("0.5")
        self.tolerance_var.set("0.8")

        self.results_text.delete("1.0", tk.END)
        self.results_text.insert(
            "1.0",
            "Results will appear here after analysis.\n\n"
            "Supported inputs: TIFF and DICOM images.",
        )

        if self.canvas is not None:
            self.canvas.get_tk_widget().destroy()
            self.canvas = None

        self.plot_placeholder.place(relx=0.5, rely=0.5, anchor="center")

        self.export_button.configure(state="disabled")
        self.status_var.set("Reset complete. Select an image and click Analyze.")

    def _set_controls_enabled(self, enabled: bool) -> None:
        """Enable/disable controls during background analysis."""
        state = "normal" if enabled else "disabled"

        self.browse_button.configure(state=state)
        self.analyze_button.configure(state=state)
        self.reset_button.configure(state=state)


def main() -> None:
    """App entry point."""
    if TKDND_AVAILABLE and TkinterDnD is not None:
        root = TkinterDnD.Tk()
        drag_drop_enabled = True
    else:
        root = tk.Tk()
        drag_drop_enabled = False

    app = StarshotGUI(root, drag_drop_enabled=drag_drop_enabled)
    root.mainloop()


if __name__ == "__main__":
    main()
