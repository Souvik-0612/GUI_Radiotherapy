#!/usr/bin/env python3
"""
LINAC Output Calibration App (IAEA TRS-398 Photon)
Single-file Tkinter application using pylinac's TRS398Photon class.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from pylinac.calibration import trs398
except Exception as exc:
    raise SystemExit(
        "pylinac is required. Install with: pip install pylinac\n"
        f"Import error: {exc}"
    )


# Common chamber models seen in TRS-398 workflows.
# Users can still type their own code in the combobox.
DEFAULT_CHAMBERS = [
    "30010",
    "30011",
    "30012",
    "30013",
    "30015",
    "CC13",
    "CC13S",
    "A12",
    "A1SL",
    "FC65-G",
]


@dataclass
class CalibrationInput:
    unit: str
    setup: str
    energy: float
    temp_c: float
    pressure_mmhg: float
    n_dw: float
    chamber: str
    mu: float
    quality_mode: str  # "TPR20/10" or "PDD"
    quality_value: float
    voltage_reference: int
    voltage_reduced: int
    m_reference: tuple[float, float, float]
    m_opposite: tuple[float, float, float]
    m_reduced: tuple[float, float, float]
    physicist: str
    k_elec: float = 1.0
    fff: bool = False


class TRS398Engine:
    """Wraps pylinac TRS398Photon computations with input conversion/validation helpers."""

    KPA_PER_MMHG = 0.133322368

    @staticmethod
    def kpa_to_mmhg(kpa: float) -> float:
        return kpa / TRS398Engine.KPA_PER_MMHG

    @staticmethod
    def _quality_to_tpr_and_pdd(quality_mode: str, quality_value: float) -> tuple[float, float, bool]:
        """
        Returns (tpr2010, clinical_pdd_zref, used_estimate).

        Physics note:
        - TRS-398 kQ for photons is parameterized by beam quality (commonly TPR20,10).
        - In SSD workflows, dose conversion to zmax also needs clinical PDD at zref.
        - If only one metric is supplied, the complementary metric is estimated by an empirical conversion.
          For strictest protocol handling, enter TPR20,10 directly when available.
        """
        if quality_mode == "TPR20/10":
            tpr = quality_value
            # Empirical inverse of common relation for megavoltage photons:
            # TPR20,10 = 1.2661 * PDD20,10 - 0.0595, where PDD is fraction.
            # Here we estimate a clinical PDD-like percentage to support SSD output conversion.
            pdd_fraction_est = (tpr + 0.0595) / 1.2661
            pdd_percent_est = pdd_fraction_est * 100.0
            return tpr, pdd_percent_est, True

        # quality_mode == "PDD"
        pdd_percent = quality_value
        pdd_fraction = pdd_percent / 100.0
        tpr_est = 1.2661 * pdd_fraction - 0.0595
        return tpr_est, pdd_percent, True

    @staticmethod
    def validate_ks_inputs(
        voltage_reference: int,
        voltage_reduced: int,
        m_reference: tuple[float, float, float],
        m_reduced: tuple[float, float, float],
    ):
        """Validate inputs that most commonly trigger TRS-398 kS errors."""
        allowed = {2.0, 2.5, 3.0, 3.5, 4.0, 5.0}

        if voltage_reduced == 0:
            raise ValueError("Reduced voltage cannot be zero.")

        # kS fit depends on |Vref/Vred| being one of the allowed TRS-398 values.
        v_ratio = abs(voltage_reference / voltage_reduced)
        if round(v_ratio, 6) not in allowed:
            raise ValueError(
                "Invalid voltage ratio for kS. Use |Vref/Vred| in {2, 2.5, 3, 3.5, 4, 5}. "
                "Examples: 400/200, 500/250, -300/-150."
            )

        mean_ref = sum(m_reference) / len(m_reference)
        mean_red = sum(m_reduced) / len(m_reduced)
        if mean_red == 0:
            raise ValueError("Reduced-voltage mean reading is zero; cannot compute kS.")

    @staticmethod
    def build_photon_obj(data: CalibrationInput):
        press_kpa = trs398.mmHg2kPa(data.pressure_mmhg)
        tpr2010, clinical_pdd_zref, used_estimate = TRS398Engine._quality_to_tpr_and_pdd(
            data.quality_mode,
            data.quality_value,
        )

        obj = trs398.TRS398Photon(
            unit=data.unit,
            setup=data.setup,
            chamber=data.chamber,
            temp=data.temp_c,
            press=press_kpa,
            n_dw=data.n_dw,
            clinical_pdd_zref=clinical_pdd_zref,
            tpr2010=tpr2010,
            energy=data.energy,
            fff=data.fff,
            k_elec=data.k_elec,
            voltage_reference=data.voltage_reference,
            voltage_reduced=data.voltage_reduced,
            m_reference=data.m_reference,
            m_opposite=data.m_opposite,
            m_reduced=data.m_reduced,
            mu=data.mu,
            tissue_correction=1.0,
            physicist=data.physicist,
        )
        return obj, press_kpa, used_estimate, tpr2010, clinical_pdd_zref

    @staticmethod
    def dose_at_zref_cgy(obj, mu: float) -> float:
        """
        Return total dose at zref in cGy.

        Compatibility note:
        - Newer pylinac exposes dose_mu_zref (Gy/MU), so total Gy = dose_mu_zref * MU.
        - Some versions may expose dose_zref (Gy) directly.
        """
        if hasattr(obj, "dose_mu_zref"):
            return float(obj.dose_mu_zref) * mu * 100.0
        if hasattr(obj, "dose_zref"):
            return float(obj.dose_zref) * 100.0
        raise AttributeError(
            "TRS398Photon object has neither 'dose_mu_zref' nor 'dose_zref'. "
            "Please check pylinac version compatibility."
        )

    @staticmethod
    def kq_value(obj) -> float:
        """Return beam quality correction factor kQ across pylinac naming variants."""
        if hasattr(obj, "k_q"):
            return float(obj.k_q)
        if hasattr(obj, "kq"):
            return float(obj.kq)
        raise AttributeError(
            "TRS398Photon object has neither 'k_q' nor 'kq'. "
            "Please check pylinac version compatibility."
        )


class LINACOutputApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LINAC Output Calibration - IAEA TRS-398 (Photon)")
        self.geometry("1080x760")
        self.minsize(980, 700)

        self.style = ttk.Style(self)
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self.result_vars: dict[str, tk.StringVar] = {}
        self.inputs: dict[str, tk.Variable] = {}
        self.current_obj = None
        self.current_data: CalibrationInput | None = None

        self._build_ui()

    def _build_ui(self):
        main = ttk.Frame(self, padding=14)
        main.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(
            main,
            text="Medical LINAC Output Calibration (TRS-398 Photon)",
            font=("Helvetica", 16, "bold"),
        )
        title.pack(anchor="w", pady=(0, 10))

        top = ttk.Frame(main)
        top.pack(fill=tk.X)

        left = ttk.LabelFrame(top, text="Input Parameters", padding=10)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        right = ttk.LabelFrame(top, text="Calculated Results", padding=10)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._build_inputs(left)
        self._build_results(right)

        controls = ttk.Frame(main)
        controls.pack(fill=tk.X, pady=(10, 8))

        ttk.Button(controls, text="Compute", command=self.compute).pack(side=tk.LEFT)
        ttk.Button(controls, text="Adjust Output", command=self.adjust_output).pack(side=tk.LEFT, padx=6)
        ttk.Button(controls, text="Generate TRS-398 PDF", command=self.export_pdf).pack(side=tk.LEFT)
        ttk.Button(controls, text="Export Monthly CSV", command=self.export_csv_row).pack(side=tk.LEFT, padx=6)
        ttk.Button(controls, text="Clear", command=self.clear_all).pack(side=tk.LEFT)

        summary_frame = ttk.LabelFrame(main, text="Audit Summary", padding=8)
        summary_frame.pack(fill=tk.BOTH, expand=True)

        self.summary_text = tk.Text(summary_frame, height=12, wrap=tk.WORD)
        self.summary_text.pack(fill=tk.BOTH, expand=True)

    def _build_inputs(self, parent: ttk.LabelFrame):
        fields = ttk.Frame(parent)
        fields.pack(fill=tk.BOTH, expand=True)

        self.inputs["unit"] = tk.StringVar(value="TrueBeam1")
        self.inputs["setup"] = tk.StringVar(value="SSD")
        self.inputs["energy"] = tk.StringVar(value="6")
        self.inputs["temp_c"] = tk.StringVar(value="22.0")
        self.inputs["pressure_mmhg"] = tk.StringVar(value="755")
        self.inputs["pressure_unit"] = tk.StringVar(value="mmHg")
        self.inputs["n_dw"] = tk.StringVar(value="5.443")
        self.inputs["chamber"] = tk.StringVar(value="30013")
        self.inputs["mu"] = tk.StringVar(value="200")
        self.inputs["quality_mode"] = tk.StringVar(value="PDD")
        self.inputs["quality_value"] = tk.StringVar(value="66.5")
        self.inputs["voltage_reference"] = tk.StringVar(value="-300")
        self.inputs["voltage_reduced"] = tk.StringVar(value="-150")
        self.inputs["m_ref1"] = tk.StringVar(value="25.65")
        self.inputs["m_ref2"] = tk.StringVar(value="25.66")
        self.inputs["m_ref3"] = tk.StringVar(value="25.65")
        self.inputs["m_opp1"] = tk.StringVar(value="25.64")
        self.inputs["m_opp2"] = tk.StringVar(value="25.65")
        self.inputs["m_opp3"] = tk.StringVar(value="25.65")
        self.inputs["m_red1"] = tk.StringVar(value="25.64")
        self.inputs["m_red2"] = tk.StringVar(value="25.63")
        self.inputs["m_red3"] = tk.StringVar(value="25.63")
        self.inputs["physicist"] = tk.StringVar(value="")

        row = 0
        self._add_entry(fields, "Unit Name", "unit", row)
        row += 1

        self._add_combobox(fields, "Setup", "setup", ["SSD", "SAD"], row, readonly=True)
        row += 1

        self._add_entry(fields, "Energy (MV)", "energy", row)
        row += 1

        self._add_entry(fields, "Temperature (°C)", "temp_c", row)
        row += 1

        self._add_pressure_input(fields, row)
        row += 1

        self._add_entry(fields, "ND,w (Gy/nC)", "n_dw", row)
        row += 1

        self._add_combobox(fields, "Chamber Model", "chamber", DEFAULT_CHAMBERS, row, readonly=False)
        row += 1

        self._add_entry(fields, "MU Delivered", "mu", row)
        row += 1

        self._add_combobox(fields, "Quality Input", "quality_mode", ["TPR20/10", "PDD"], row, readonly=True)
        row += 1

        self._add_entry(fields, "TPR20/10 or PDD (%)", "quality_value", row)
        row += 1

        self._add_entry(fields, "Reference Voltage (V)", "voltage_reference", row)
        row += 1

        self._add_entry(fields, "Reduced Voltage (V)", "voltage_reduced", row)
        row += 1

        self._add_triplet(fields, "Reference Readings (nC)", ["m_ref1", "m_ref2", "m_ref3"], row)
        row += 1

        self._add_triplet(fields, "Opposite Polarity (nC)", ["m_opp1", "m_opp2", "m_opp3"], row)
        row += 1

        self._add_triplet(fields, "Reduced Voltage (nC)", ["m_red1", "m_red2", "m_red3"], row)
        row += 1

        self._add_entry(fields, "Physicist", "physicist", row)

    def _build_results(self, parent: ttk.LabelFrame):
        keys = [
            "Pressure (kPa)",
            "kTP",
            "kS",
            "kPol",
            "kQ",
            "Dose at zref (cGy)",
            "Dose/MU at zmax (cGy/MU)",
            "Deviation from 1 cGy/MU (%)",
            "Quality Interpretation",
        ]

        for i, key in enumerate(keys):
            ttk.Label(parent, text=f"{key}:").grid(row=i, column=0, sticky="w", pady=4)
            var = tk.StringVar(value="-")
            self.result_vars[key] = var

            label = ttk.Label(parent, textvariable=var, font=("Helvetica", 11, "bold"))
            label.grid(row=i, column=1, sticky="w", padx=10)

            if key == "Deviation from 1 cGy/MU (%)":
                self.deviation_label = label

    def _add_entry(self, parent, label, key, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(parent, textvariable=self.inputs[key], width=22).grid(row=row, column=1, sticky="w", padx=8)

    def _add_combobox(self, parent, label, key, values, row, readonly=True):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        state = "readonly" if readonly else "normal"
        cb = ttk.Combobox(parent, textvariable=self.inputs[key], values=values, width=19, state=state)
        cb.grid(row=row, column=1, sticky="w", padx=8)

    def _add_triplet(self, parent, label, keys, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=1, sticky="w", padx=8)
        for idx, key in enumerate(keys):
            ttk.Entry(frame, textvariable=self.inputs[key], width=7).grid(row=0, column=idx, padx=(0, 4))

    def _add_pressure_input(self, parent, row):
        ttk.Label(parent, text="Pressure").grid(row=row, column=0, sticky="w", pady=3)
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=1, sticky="w", padx=8)
        ttk.Entry(frame, textvariable=self.inputs["pressure_mmhg"], width=12).grid(row=0, column=0, padx=(0, 4))
        ttk.Combobox(
            frame,
            textvariable=self.inputs["pressure_unit"],
            values=["mmHg", "kPa"],
            width=8,
            state="readonly",
        ).grid(row=0, column=1)

    def _to_float(self, key: str, field_name: str) -> float:
        try:
            return float(self.inputs[key].get().strip())
        except Exception:
            raise ValueError(f"Invalid numeric input: {field_name}")

    def _to_int(self, key: str, field_name: str) -> int:
        try:
            return int(float(self.inputs[key].get().strip()))
        except Exception:
            raise ValueError(f"Invalid integer input: {field_name}")

    def _validate(self, data: CalibrationInput):
        if data.energy <= 0:
            raise ValueError("Energy must be > 0 MV.")
        if not (500 <= data.pressure_mmhg <= 820):
            raise ValueError("Pressure (mmHg) is outside expected range.")
        if not (10 <= data.temp_c <= 40):
            raise ValueError("Temperature is outside expected range.")
        if data.n_dw <= 0:
            raise ValueError("ND,w must be > 0.")
        if data.mu <= 0:
            raise ValueError("MU delivered must be > 0.")
        if not data.physicist.strip():
            raise ValueError("Physicist name is required.")
        if data.quality_mode == "TPR20/10" and not (0.50 <= data.quality_value <= 0.90):
            raise ValueError("TPR20/10 should typically be between 0.50 and 0.90.")
        if data.quality_mode == "PDD" and not (40 <= data.quality_value <= 90):
            raise ValueError("PDD (%) should typically be between 40 and 90.")
        TRS398Engine.validate_ks_inputs(
            data.voltage_reference,
            data.voltage_reduced,
            data.m_reference,
            data.m_reduced,
        )

    def collect_input(self) -> CalibrationInput:
        pressure_value = self._to_float("pressure_mmhg", "Pressure")
        pressure_unit = self.inputs["pressure_unit"].get().strip() or "mmHg"
        if pressure_unit == "kPa":
            pressure_mmhg = TRS398Engine.kpa_to_mmhg(pressure_value)
        else:
            pressure_mmhg = pressure_value

        data = CalibrationInput(
            unit=self.inputs["unit"].get().strip() or "LINAC",
            setup=self.inputs["setup"].get().strip() or "SSD",
            energy=self._to_float("energy", "Energy (MV)"),
            temp_c=self._to_float("temp_c", "Temperature"),
            pressure_mmhg=pressure_mmhg,
            n_dw=self._to_float("n_dw", "ND,w"),
            chamber=self.inputs["chamber"].get().strip(),
            mu=self._to_float("mu", "MU delivered"),
            quality_mode=self.inputs["quality_mode"].get().strip(),
            quality_value=self._to_float("quality_value", "Quality value"),
            voltage_reference=self._to_int("voltage_reference", "Reference voltage"),
            voltage_reduced=self._to_int("voltage_reduced", "Reduced voltage"),
            m_reference=(
                self._to_float("m_ref1", "Reference reading 1"),
                self._to_float("m_ref2", "Reference reading 2"),
                self._to_float("m_ref3", "Reference reading 3"),
            ),
            m_opposite=(
                self._to_float("m_opp1", "Opposite polarity reading 1"),
                self._to_float("m_opp2", "Opposite polarity reading 2"),
                self._to_float("m_opp3", "Opposite polarity reading 3"),
            ),
            m_reduced=(
                self._to_float("m_red1", "Reduced voltage reading 1"),
                self._to_float("m_red2", "Reduced voltage reading 2"),
                self._to_float("m_red3", "Reduced voltage reading 3"),
            ),
            physicist=self.inputs["physicist"].get().strip(),
        )
        self._validate(data)
        return data

    def compute(self):
        try:
            data = self.collect_input()
            obj, press_kpa, used_estimate, tpr2010, clinical_pdd_zref = TRS398Engine.build_photon_obj(data)
            kq = TRS398Engine.kq_value(obj)

            dose_zref_cgy = TRS398Engine.dose_at_zref_cgy(obj, data.mu)
            dose_mu_zmax = obj.dose_mu_zmax
            deviation = (dose_mu_zmax - 1.0) * 100.0

            self.current_obj = obj
            self.current_data = data

            # Physics notes for correction factors used:
            # kTP: Corrects raw ionization for ambient air density (temperature/pressure effects).
            # kS: Corrects for ion recombination (collection efficiency at reference/reduced voltages).
            # kPol: Corrects polarity dependence by averaging opposite-bias measurements.
            # kQ: Converts chamber calibration ND,w(60Co) to user beam quality Q via TRS-398 tables.
            self.result_vars["Pressure (kPa)"].set(f"{press_kpa:.3f}")
            self.result_vars["kTP"].set(f"{obj.k_tp:.5f}")
            self.result_vars["kS"].set(f"{obj.k_s:.5f}")
            self.result_vars["kPol"].set(f"{obj.k_pol:.5f}")
            self.result_vars["kQ"].set(f"{kq:.5f}")
            self.result_vars["Dose at zref (cGy)"].set(f"{dose_zref_cgy:.3f}")
            self.result_vars["Dose/MU at zmax (cGy/MU)"].set(f"{dose_mu_zmax:.5f}")
            self.result_vars["Deviation from 1 cGy/MU (%)"].set(f"{deviation:+.2f}%")

            quality_txt = (
                f"Input {data.quality_mode}={data.quality_value:.4f} -> "
                f"TPR20/10={tpr2010:.4f}, Clinical PDD={clinical_pdd_zref:.2f}%"
            )
            if used_estimate:
                quality_txt += " (empirical conversion used)"
            self.result_vars["Quality Interpretation"].set(quality_txt)

            # Tolerance warning (>2%)
            style = "Red.TLabel" if abs(deviation) > 2.0 else "Green.TLabel"
            self.style.configure("Red.TLabel", foreground="red")
            self.style.configure("Green.TLabel", foreground="darkgreen")
            self.deviation_label.configure(style=style)

            self._write_summary(adjusted=False)

        except Exception as exc:
            messagebox.showerror("Input/Calculation Error", str(exc))

    def adjust_output(self):
        if self.current_data is None:
            self.compute()
            if self.current_data is None:
                return

        dialog = tk.Toplevel(self)
        dialog.title("Adjust Output - New Readings")
        dialog.transient(self)
        dialog.grab_set()

        vars_new = {
            "r1": tk.StringVar(value=self.inputs["m_ref1"].get()),
            "r2": tk.StringVar(value=self.inputs["m_ref2"].get()),
            "r3": tk.StringVar(value=self.inputs["m_ref3"].get()),
            "o1": tk.StringVar(value=self.inputs["m_opp1"].get()),
            "o2": tk.StringVar(value=self.inputs["m_opp2"].get()),
            "o3": tk.StringVar(value=self.inputs["m_opp3"].get()),
            "v1": tk.StringVar(value=self.inputs["m_red1"].get()),
            "v2": tk.StringVar(value=self.inputs["m_red2"].get()),
            "v3": tk.StringVar(value=self.inputs["m_red3"].get()),
        }

        def add_row(lbl, keys, row):
            ttk.Label(dialog, text=lbl).grid(row=row, column=0, sticky="w", pady=4, padx=8)
            frm = ttk.Frame(dialog)
            frm.grid(row=row, column=1, sticky="w", padx=6)
            for i, key in enumerate(keys):
                ttk.Entry(frm, width=8, textvariable=vars_new[key]).grid(row=0, column=i, padx=(0, 4))

        add_row("New Reference Readings (nC)", ["r1", "r2", "r3"], 0)
        add_row("New Opposite Readings (nC)", ["o1", "o2", "o3"], 1)
        add_row("New Reduced Readings (nC)", ["v1", "v2", "v3"], 2)

        def run_adjustment():
            try:
                data = self.current_data
                assert data is not None

                adjusted_data = CalibrationInput(
                    **{**data.__dict__},
                    m_reference=(float(vars_new["r1"].get()), float(vars_new["r2"].get()), float(vars_new["r3"].get())),
                    m_opposite=(float(vars_new["o1"].get()), float(vars_new["o2"].get()), float(vars_new["o3"].get())),
                    m_reduced=(float(vars_new["v1"].get()), float(vars_new["v2"].get()), float(vars_new["v3"].get())),
                )
                self._validate(adjusted_data)
                obj, press_kpa, used_estimate, tpr2010, clinical_pdd_zref = TRS398Engine.build_photon_obj(adjusted_data)
                kq = TRS398Engine.kq_value(obj)

                dose_zref_cgy = TRS398Engine.dose_at_zref_cgy(obj, adjusted_data.mu)
                dose_mu_zmax = obj.dose_mu_zmax
                deviation = (dose_mu_zmax - 1.0) * 100.0

                self.current_obj = obj
                self.current_data = adjusted_data

                self.result_vars["Pressure (kPa)"].set(f"{press_kpa:.3f}")
                self.result_vars["kTP"].set(f"{obj.k_tp:.5f}")
                self.result_vars["kS"].set(f"{obj.k_s:.5f}")
                self.result_vars["kPol"].set(f"{obj.k_pol:.5f}")
                self.result_vars["kQ"].set(f"{kq:.5f}")
                self.result_vars["Dose at zref (cGy)"].set(f"{dose_zref_cgy:.3f}")
                self.result_vars["Dose/MU at zmax (cGy/MU)"].set(f"{dose_mu_zmax:.5f}")
                self.result_vars["Deviation from 1 cGy/MU (%)"].set(f"{deviation:+.2f}%")

                quality_txt = (
                    f"Input {adjusted_data.quality_mode}={adjusted_data.quality_value:.4f} -> "
                    f"TPR20/10={tpr2010:.4f}, Clinical PDD={clinical_pdd_zref:.2f}%"
                )
                if used_estimate:
                    quality_txt += " (empirical conversion used)"
                self.result_vars["Quality Interpretation"].set(quality_txt)

                style = "Red.TLabel" if abs(deviation) > 2.0 else "Green.TLabel"
                self.deviation_label.configure(style=style)

                self._write_summary(adjusted=True)
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("Adjustment Error", str(exc))

        ttk.Button(dialog, text="Recompute Adjusted Output", command=run_adjustment).grid(
            row=3,
            column=0,
            columnspan=2,
            pady=10,
        )

    def _write_summary(self, adjusted: bool):
        if self.current_obj is None or self.current_data is None:
            return

        obj = self.current_obj
        data = self.current_data
        kq = TRS398Engine.kq_value(obj)

        dose_mu_zmax = obj.dose_mu_zmax
        deviation = (dose_mu_zmax - 1.0) * 100.0
        status = "OUT OF TOLERANCE" if abs(deviation) > 2.0 else "WITHIN TOLERANCE"

        lines = [
            f"Date/Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Machine: {data.unit}",
            f"Physicist: {data.physicist}",
            f"Protocol: IAEA TRS-398 Photon",
            f"Calibration Type: {'Adjusted Output Check' if adjusted else 'Primary Output Check'}",
            "",
            f"Energy: {data.energy} MV | Setup: {data.setup}",
            f"Chamber: {data.chamber} | ND,w: {data.n_dw:.5f} Gy/nC",
            f"MU Delivered: {data.mu:.2f}",
            "",
            f"kTP = {obj.k_tp:.5f}",
            f"kS  = {obj.k_s:.5f}",
            f"kPol = {obj.k_pol:.5f}",
            f"kQ  = {kq:.5f}",
            "",
            f"Dose at zref: {TRS398Engine.dose_at_zref_cgy(obj, data.mu):.3f} cGy",
            f"Dose/MU at zmax: {dose_mu_zmax:.5f} cGy/MU",
            f"Deviation from 1 cGy/MU: {deviation:+.2f}%",
            f"Tolerance Assessment (±2%): {status}",
        ]

        self.summary_text.delete("1.0", tk.END)
        self.summary_text.insert(tk.END, "\n".join(lines))

    def export_pdf(self):
        if self.current_obj is None:
            self.compute()
            if self.current_obj is None:
                return

        filename = filedialog.asksaveasfilename(
            title="Save TRS-398 PDF Report",
            defaultextension=".pdf",
            filetypes=[("PDF files", "*.pdf")],
            initialfile=f"TRS398_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
        )
        if not filename:
            return

        try:
            self.current_obj.publish_pdf(filename)
            messagebox.showinfo("PDF Generated", f"Report saved to:\n{filename}")
        except Exception as exc:
            messagebox.showerror("PDF Export Error", str(exc))

    def export_csv_row(self):
        if self.current_obj is None or self.current_data is None:
            self.compute()
            if self.current_obj is None or self.current_data is None:
                return

        target = filedialog.asksaveasfilename(
            title="Save/Append Monthly Trend CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile=f"linac_trending_{datetime.now().strftime('%Y_%m')}.csv",
        )
        if not target:
            return

        path = Path(target)
        exists = path.exists()

        obj = self.current_obj
        data = self.current_data
        kq = TRS398Engine.kq_value(obj)
        dose_mu_zmax = obj.dose_mu_zmax
        deviation = (dose_mu_zmax - 1.0) * 100.0

        row = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "unit": data.unit,
            "physicist": data.physicist,
            "energy_mv": data.energy,
            "setup": data.setup,
            "chamber": data.chamber,
            "temperature_c": data.temp_c,
            "pressure_mmhg": data.pressure_mmhg,
            "mu": data.mu,
            "kTP": round(obj.k_tp, 6),
            "kS": round(obj.k_s, 6),
            "kPol": round(obj.k_pol, 6),
            "kQ": round(kq, 6),
            "dose_zref_cgy": round(TRS398Engine.dose_at_zref_cgy(obj, data.mu), 4),
            "dose_mu_zmax_cgy_per_mu": round(dose_mu_zmax, 6),
            "deviation_percent": round(deviation, 3),
            "tolerance_pass": abs(deviation) <= 2.0,
        }

        try:
            with path.open("a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                if not exists:
                    writer.writeheader()
                writer.writerow(row)
            messagebox.showinfo("CSV Export", f"Trend row appended to:\n{path}")
        except Exception as exc:
            messagebox.showerror("CSV Export Error", str(exc))

    def clear_all(self):
        for key, var in self.result_vars.items():
            var.set("-")
        self.summary_text.delete("1.0", tk.END)
        self.current_obj = None
        self.current_data = None


def main():
    app = LINACOutputApp()
    app.mainloop()


if __name__ == "__main__":
    main()