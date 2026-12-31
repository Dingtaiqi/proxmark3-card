"""
Wave 2: Full-Board 7-Rail Broadband AC PDN Impedance Z_PDN(f) (1 kHz - 500 MHz)
Uses all 83 real bypass capacitors on CORE_1V0, AUX_1V8, IO_3V3, NRF_3V3, AFE_5V, SYS_5V, VBUS
with exact (X, Y) plane spreading inductance to target ICs, package ESL (0402/0603/0805/1206),
POFV via loop inductance, VRM closed-loop output impedance, and checks:
- Original BOM vs Domestic BOM (Nominal DC-bias) vs Domestic BOM (Conservative Worst-Case DC-bias)
- Exact anti-resonance peaks vs 13.56 / 27.12 / 40 / 80 MHz clock harmonics and Target Impedance!
"""
import os, json, math
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT_DIR = "/var/tmp/r9g-em-coil/wave2_results"
os.makedirs(OUT_DIR, exist_ok=True)

with open("/var/tmp/r9g-em-coil/wave_inputs.json") as f:
    INP = json.load(f)

rail_caps = INP["rail_caps"]
ic_pos = INP["ic_pos"]

# Target IC center & VRM specs for each of the 7 PDN rails
RAIL_META = {
    "CORE_1V0": {"V": 1.0, "target_ic": "U5",  "vrm_L_uH": 2.2,  "vrm_f_bw": 120e3, "vrm_Rdc": 0.015, "I_step": 0.25, "dV_pct": 0.05},
    "AUX_1V8":  {"V": 1.8, "target_ic": "U5",  "vrm_L_uH": 0.47, "vrm_f_bw": 200e3, "vrm_Rdc": 0.098, "I_step": 0.15, "dV_pct": 0.05},
    "IO_3V3":   {"V": 3.3, "target_ic": "U5",  "vrm_L_uH": 2.2,  "vrm_f_bw": 120e3, "vrm_Rdc": 0.084, "I_step": 0.20, "dV_pct": 0.05},
    "NRF_3V3":  {"V": 3.3, "target_ic": "U6",  "vrm_L_uH": 0.0,  "vrm_f_bw": 150e3, "vrm_Rdc": 0.056, "I_step": 0.05, "dV_pct": 0.05},
    "AFE_5V":   {"V": 5.0, "target_ic": "U14", "vrm_L_uH": 1.5,  "vrm_f_bw": 100e3, "vrm_Rdc": 0.090, "I_step": 0.15, "dV_pct": 0.05},
    "SYS_5V":   {"V": 5.0, "target_ic": "U10", "vrm_L_uH": 0.0,  "vrm_f_bw": 50e3,  "vrm_Rdc": 0.140, "I_step": 0.25, "dV_pct": 0.05},
    "VBUS":     {"V": 5.0, "target_ic": "U9",  "vrm_L_uH": 0.6,  "vrm_f_bw": 10e3,  "vrm_Rdc": 0.250, "I_step": 0.25, "dV_pct": 0.10},
}

# Realistic MLCC package ESL (including 2 POFV pads/vias) and typical ESR (Ohm)
def cap_parasitics(pkg, uF):
    p = str(pkg).upper()
    if "0402" in p:
        esl = 0.48e-9; esr = 0.025 if uF <= 0.15 else 0.015
    elif "0603" in p:
        esl = 0.68e-9; esr = 0.012 if uF <= 2.5 else 0.008
    elif "0805" in p:
        esl = 0.90e-9; esr = 0.006
    elif "1206" in p:
        esl = 1.15e-9; esr = 0.005
    else:
        esl = 0.70e-9; esr = 0.015
    return esl, esr

# Realistic DC-bias derating factor by rail voltage, package, value, and scenario
def dc_bias_factor(uF, pkg, V_rail, scenario="orig", desc=""):
    # C0G / small X7R <= 0.1uF 50V have ~1.0 retention
    if uF <= 0.15:
        return 0.98
    # Estimate rated voltage from desc
    v_rated = 10.0
    for vr in (50, 25, 16, 10, 6.3):
        if f"{vr}V" in str(desc).upper():
            v_rated = float(vr); break
    ratio = V_rail / max(v_rated, 1.0)
    # High-CV MLCCs lose more C when ratio approaches 0.5-0.8
    if scenario == "orig":
        # Murata/Samsung typical retention
        if uF >= 20.0:
            return max(0.30, 1.0 - 0.70 * (ratio ** 1.2))
        elif uF >= 4.0:
            return max(0.35, 1.0 - 0.65 * (ratio ** 1.3))
        else:
            return max(0.55, 1.0 - 0.45 * (ratio ** 1.3))
    elif scenario == "dom_nom":
        # Domestic X5R/X7R (with upgraded 16V/25V ratings on C42/C49/C50/C52!)
        if uF >= 20.0:
            return max(0.35, 1.0 - 0.75 * (ratio ** 1.15))
        elif uF >= 4.0:
            return max(0.45, 1.0 - 0.65 * (ratio ** 1.25))
        else:
            return max(0.60, 1.0 - 0.45 * (ratio ** 1.25))
    else:  # dom_worst (conservative 35% floor on high-CV bulk)
        if uF >= 10.0:
            return max(0.35, 0.75 * (1.0 - 0.75 * ratio))
        elif uF >= 4.0:
            return max(0.40, 0.80 * (1.0 - 0.65 * ratio))
        else:
            return max(0.55, 0.85 * (1.0 - 0.45 * ratio))

freqs = np.logspace(3, 8.7, 1200)  # 1 kHz to 500 MHz
w = 2.0 * math.pi * freqs

print("=== WAVE 2: FULL-BOARD 7-RAIL AC PDN IMPEDANCE Z_PDN(f) (1 kHz - 500 MHz) ===", flush=True)
pdn_res = {}

for rname, meta in RAIL_META.items():
    caps = rail_caps.get(rname, [])
    tx, ty = ic_pos[meta["target_ic"]]
    Z_target = (meta["V"] * meta["dV_pct"]) / meta["I_step"]
    pdn_res[rname] = {"V": meta["V"], "Z_target_ohm": round(Z_target, 4), "n_caps": len(caps), "scenarios": {}}

    for scen in ("orig", "dom_nom", "dom_worst"):
        # VRM impedance: R_dc + j*w*L_eff_vrm (closed-loop rises up to f_bw then rolls over to output L or plane)
        L_vrm_cl = meta["vrm_Rdc"] / (2.0 * math.pi * meta["vrm_f_bw"]) + 15e-9
        Z_vrm = meta["vrm_Rdc"] + 1j * w * L_vrm_cl
        Y_tot = 1.0 / Z_vrm

        C_eff_sum = 0.0
        for c in caps:
            uF = c["uF"]
            if not uF: continue
            k_bias = dc_bias_factor(uF, c["pkg"], meta["V"], scen, c["desc"])
            C_eff = uF * 1e-6 * k_bias
            C_eff_sum += C_eff * 1e6
            esl, esr = cap_parasitics(c["pkg"], uF)
            # Plane spreading inductance from cap (cx, cy) to target IC (tx, ty): ~0.12 nH/mm on 6-layer thin-PP plane!
            cx, cy = c["xy"]
            dist_mm = math.hypot(cx - tx, cy - ty)
            L_spread = 0.12e-9 * min(dist_mm, 35.0)
            R_spread = 0.002 * min(dist_mm, 35.0)
            Z_c = (esr + R_spread) + 1j * w * (esl + L_spread) + 1.0 / (1j * w * C_eff)
            Y_tot += 1.0 / Z_c

        # Add on-die + interplane capacitance (~2 nF on FPGA rails, 0.5 nF others)
        C_die = 2.0e-9 if meta["target_ic"] == "U5" else 0.5e-9
        Y_tot += 1j * w * C_die

        Z_pdn = np.abs(1.0 / Y_tot)
        # Find worst peak below 100 MHz (critical switching/clock band!) and values at 13.56, 27.12, 40, 80 MHz
        m100 = freqs <= 100e6
        i_pk = int(np.argmax(Z_pdn[m100]))
        f_pk_MHz = float(freqs[m100][i_pk] / 1e6)
        Z_pk = float(Z_pdn[m100][i_pk])

        def z_at(f0):
            return round(float(Z_pdn[int(np.argmin(np.abs(freqs - f0)))]), 4)

        pdn_res[rname]["scenarios"][scen] = {
            "C_eff_total_uF": round(C_eff_sum, 2),
            "Z_peak_sub100MHz_ohm": round(Z_pk, 4),
            "f_peak_MHz": round(f_pk_MHz, 3),
            "Z_at_13p56MHz": z_at(13.56e6),
            "Z_at_27p12MHz": z_at(27.12e6),
            "Z_at_40MHz": z_at(40e6),
            "Z_at_80MHz": z_at(80e6),
            "below_target_sub100MHz": bool(Z_pk <= Z_target),
            "Z_curve": Z_pdn.tolist() if scen != "dom_worst" else None,
        }
    s_o = pdn_res[rname]["scenarios"]["orig"]
    s_d = pdn_res[rname]["scenarios"]["dom_nom"]
    s_w = pdn_res[rname]["scenarios"]["dom_worst"]
    print(f"  {rname:8s} (Z_tgt={Z_target:.3f}Ω) | Orig: C_eff={s_o['C_eff_total_uF']:5.1f}uF Zpk={s_o['Z_peak_sub100MHz_ohm']:.3f}Ω@{s_o['f_peak_MHz']:5.2f}MHz | DomNom: C_eff={s_d['C_eff_total_uF']:5.1f}uF Zpk={s_d['Z_peak_sub100MHz_ohm']:.3f}Ω@{s_d['f_peak_MHz']:5.2f}MHz | DomWorst: Zpk={s_w['Z_peak_sub100MHz_ohm']:.3f}Ω", flush=True)

# Save JSON without giant arrays
save_res = {}
for rname, d in pdn_res.items():
    save_res[rname] = {k: v for k, v in d.items() if k != "scenarios"}
    save_res[rname]["scenarios"] = {sc: {k: v for k, v in sd.items() if k != "Z_curve"} for sc, sd in d["scenarios"].items()}
with open(os.path.join(OUT_DIR, "wave2_pdn_results.json"), "w") as f:
    json.dump(save_res, f, indent=2)

# Plot 2x4 grid of all 7 PDN rails
fig, axes = plt.subplots(2, 4, figsize=(17.5, 8.2), dpi=160)
axes = axes.ravel()
for idx, rname in enumerate(["CORE_1V0", "AUX_1V8", "IO_3V3", "NRF_3V3", "AFE_5V", "SYS_5V", "VBUS"]):
    ax = axes[idx]
    ax.loglog(freqs/1e6, pdn_res[rname]["scenarios"]["orig"]["Z_curve"], "b--", lw=1.6, label="Original BOM")
    ax.loglog(freqs/1e6, pdn_res[rname]["scenarios"]["dom_nom"]["Z_curve"], "r-", lw=1.8, label="Domestic BOM")
    ax.axhline(pdn_res[rname]["Z_target_ohm"], color="green", ls=":", lw=1.4, label=f"Z_tgt={pdn_res[rname]['Z_target_ohm']:.2f}Ω")
    for fm in (13.56, 27.12, 80.0):
        ax.axvline(fm, color="gray", ls=":", alpha=0.4)
    ax.set_title(f"{rname} ({pdn_res[rname]['n_caps']} caps)")
    ax.set_xlabel("Frequency (MHz)"); ax.set_ylabel("|Z_PDN| (Ohm)")
    ax.set_xlim(1e-3, 500); ax.set_ylim(1e-3, 5.0)
    ax.grid(True, which="both", alpha=0.25); ax.legend(fontsize=7)

# Panel 8: Summary bar chart of Peak Z_PDN (<100MHz) vs Z_target
ax7 = axes[7]
rnames = ["CORE_1V0", "AUX_1V8", "IO_3V3", "NRF_3V3", "AFE_5V", "SYS_5V", "VBUS"]
x = np.arange(len(rnames))
ax7.bar(x - 0.2, [pdn_res[r]["scenarios"]["orig"]["Z_peak_sub100MHz_ohm"] for r in rnames], 0.35, label="Orig Peak Z")
ax7.bar(x + 0.2, [pdn_res[r]["scenarios"]["dom_nom"]["Z_peak_sub100MHz_ohm"] for r in rnames], 0.35, label="Dom Peak Z")
ax7.plot(x, [pdn_res[r]["Z_target_ohm"] for r in rnames], "go--", lw=1.8, label="Z_target")
ax7.set_xticks(x); ax7.set_xticklabels(rnames, rotation=35, fontsize=8)
ax7.set_title("Sub-100 MHz Peak |Z_PDN| vs Target")
ax7.set_ylabel("Impedance (Ohm)"); ax7.grid(True, alpha=0.3); ax7.legend(fontsize=8)

plt.tight_layout()
plt.savefig(os.path.join(OUT_DIR, "wave2_pdn_impedance_7rails.png"), dpi=160)
plt.close(fig)
print("WAVE 2 PDN DONE & SAVED!", flush=True)
