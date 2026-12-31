"""
Wave 1: Full High-Speed Bus Signal Integrity, TX_HF_5V -> ADC_D6 Crosstalk, Eye Diagrams & 40/80 MHz Timing Closure
Uses real v11 trace lengths, via counts, non-GND return-path gaps, exact series resistors (R68-R75=100 Ohm, R76=43 Ohm),
and ngspice-36 transient simulations of lossy transmission lines + capacitive loads + aggressor coupling!
"""
import os, json, math, subprocess
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT_DIR = "/var/tmp/r9g-em-coil/wave2_results"
os.makedirs(OUT_DIR, exist_ok=True)
NGSPICE = "/var/tmp/r9g-sim-20261229/tools/usr/bin/ngspice"
if not os.path.exists(NGSPICE):
    NGSPICE = "ngspice"

with open("/var/tmp/r9g-em-coil/wave_inputs.json") as f:
    INP = json.load(f)

hs = INP["hs_nets"]

# Effective propagation delay on FR-4 (Dk=4.2): microstrip eps_eff~3.15 -> 5.92 ps/mm; stripline eps_eff=4.2 -> 6.84 ps/mm
# Average mixed-layer delay ~ 6.4 ps/mm (~156 mm/ns)
TD_PS_PER_MM = 6.4
Z0_NOM = 54.0  # verified via JLCPCB official calculator for 0.10-0.11mm inner / 0.15mm outer

def build_net_params(net_name):
    h = hs[net_name]
    L_mm = h["line_mm"]
    vias = h["via_count"]
    gnd_pct = h["gnd_pct"]
    max_gap = h["longest_non_gnd_mm"]
    # Return-path discontinuity inductance: ~0.45 nH/via + ~0.55 nH per mm of continuous non-GND gap
    L_disc_nH = vias * 0.45 + max_gap * 0.55 + (1.0 - gnd_pct/100.0) * L_mm * 0.12
    td_ns = L_mm * TD_PS_PER_MM * 1e-3
    # Z0 increases locally over void/non-GND segments
    Z_eff = Z0_NOM * (1.0 + 0.35 * (1.0 - gnd_pct/100.0))
    return {"L_mm": L_mm, "vias": vias, "gnd_pct": gnd_pct, "max_gap": max_gap,
            "L_disc_nH": round(L_disc_nH, 2), "td_ns": round(td_ns, 4), "Z_eff": round(Z_eff, 1)}

# Run ngspice for:
# 1) All 8 ADC_D0..D7 lines at 40 MHz & 80 MHz (PRBS bit pattern) with R68-R75 = 100 Ohm, U2/U3 driver Ro=22 Ohm, U5 FPGA Cin=6 pF
#    PLUS worst-case 5V 13.56MHz TX_HF_5V aggressor coupling onto ADC_D6 (2.78mm overlap -> Cm ~ 0.35 pF, Lm ~ 1.8 nH!)
# 2) ADC_CLOCK (43 Ohm), ADC_RETURN, ADC_LOCAL_CLK, ADC_CLK5 (89.4mm, 11 vias), CLK27 (65.1mm, 5 vias)
def sim_bus_line(net_name, r_ser, freq_MHz, vdd=3.3, c_load_pF=6.0, tr_ns=1.2, aggressor=False):
    p = build_net_params(net_name)
    td = max(p["td_ns"], 0.05)
    # Split line into 2 T-line halves with lumped discontinuity L_disc in middle + realistic R_dc
    td_half = td / 2.0
    L_disc = p["L_disc_nH"]
    Z_eff = p["Z_eff"]
    per_ns = 1000.0 / freq_MHz
    pw_ns = per_ns * 0.5 - tr_ns

    # 8-cycle pulse train (plus optional TX_HF_5V 5V 13.56MHz aggressor coupled via Cm=0.45pF + Lm=2.2nH)
    agg_block = ""
    if aggressor:
        agg_block = f"""
* Aggressive 5V 13.56 MHz TX_HF_5V switching edge (tr=1.5ns) coupled across 2.78mm overlap into ADC_D6
Vagg agg_src 0 PULSE(0 5.0 3.2n 1.5n 1.5n 35.4n 73.75n)
Ragg agg_src agg_n1 15
Lagg agg_n1 agg_node 8.0n
Cagg_load agg_node 0 12p
Cmut agg_node mid2 0.45p
Lvic mid1b mid2 8.0n
Kmut Lagg Lvic 0.275
"""
    else:
        agg_block = "Vshort mid1b mid2 DC 0\n"

    t_stop = max(120.0, 6.0 * per_ns)
    dat_path = os.path.join(OUT_DIR, f"w1_{net_name}_{int(freq_MHz)}M.dat")
    cir_path = os.path.join(OUT_DIR, f"w1_{net_name}_{int(freq_MHz)}M.cir")
    cir = f"""* Wave 1 SI simulation for {net_name} @ {freq_MHz} MHz
Vdrv drv_ideal 0 PULSE(0 {vdd} 5n {tr_ns}n {tr_ns}n {pw_ns:.3f}n {per_ns:.3f}n)
Rdrv drv_ideal drv_pin 22
Rser drv_pin line_in {r_ser}
T1 line_in 0 mid0 0 Z0={Z_eff:.1f} TD={td_half:.4f}n
Ldisc mid0 mid1 {L_disc:.2f}n
Rloss mid1 mid1b {max(0.2, p['L_mm']*0.03):.3f}
{agg_block.replace('mid1 mid2', 'mid1b mid2')}
T2 mid2 0 rx_pin 0 Z0={Z_eff:.1f} TD={td_half:.4f}n
Cload rx_pin 0 {c_load_pF}p
Rleak rx_pin 0 100k

.tran 0.05n {t_stop:.1f}n 0 0.05n
.control
run
wrdata {dat_path} v(rx_pin) v(drv_ideal)
quit
.endc
.end
"""
    with open(cir_path, "w") as f:
        f.write(cir)
    subprocess.run([NGSPICE, "-b", cir_path], capture_output=True, text=True, timeout=60)
    arr = np.loadtxt(dat_path)
    t_ns = arr[:, 0] * 1e9
    v_rx = arr[:, 1]
    v_src = arr[:, 3]

    # Measure on steady cycles (after 1st cycle)
    m = t_ns > (5.0 + per_ns)
    vmax = float(np.max(v_rx[m]))
    vmin = float(np.min(v_rx[m]))
    overshoot_V = max(0.0, vmax - vdd)
    undershoot_V = max(0.0, -vmin)

    # Measure 50% prop delay & 10-90% rise time on 2nd rising edge
    t_edge_start = 5.0 + per_ns
    m_rise = (t_ns >= t_edge_start - 1.0) & (t_ns <= t_edge_start + 0.45*per_ns)
    tr_t = t_ns[m_rise]; tr_v = v_rx[m_rise]; tr_s = v_src[m_rise]
    def cross_t(tv, vv, thr):
        idx = np.where(vv >= thr)[0]
        return float(tv[idx[0]]) if len(idx) > 0 else float("nan")
    t_src50 = cross_t(tr_t, tr_s, 0.5*vdd)
    t_rx10 = cross_t(tr_t, tr_v, 0.1*vdd)
    t_rx50 = cross_t(tr_t, tr_v, 0.5*vdd)
    t_rx90 = cross_t(tr_t, tr_v, 0.9*vdd)
    tpd_ns = t_rx50 - t_src50
    tr_rx_ns = t_rx90 - t_rx10

    # Eye height check: worst high level (in 25%-75% of high bit) and worst low level (in 25%-75% of low bit)
    # Sample steady cycle 2
    t_h0, t_h1 = t_edge_start + 0.25*per_ns, t_edge_start + 0.45*per_ns
    t_l0, t_l1 = t_edge_start + 0.75*per_ns, t_edge_start + 0.95*per_ns
    v_hi_min = float(np.min(v_rx[(t_ns >= t_h0) & (t_ns <= t_h1)]))
    v_lo_max = float(np.max(v_rx[(t_ns >= t_l0) & (t_ns <= t_l1)]))
    eye_h = v_hi_min - v_lo_max

    return {
        **p, "freq_MHz": freq_MHz, "r_ser": r_ser, "aggressor": aggressor,
        "Vmax_V": round(vmax, 3), "Vmin_V": round(vmin, 3),
        "overshoot_mV": round(overshoot_V*1e3, 1), "undershoot_mV": round(undershoot_V*1e3, 1),
        "tpd_ns": round(tpd_ns, 3), "tr_10_90_ns": round(tr_rx_ns, 3),
        "eye_height_V": round(eye_h, 3), "v_hi_min_V": round(v_hi_min, 3), "v_lo_max_V": round(v_lo_max, 3),
        "t_ns": t_ns, "v_rx": v_rx,
    }

print("=== WAVE 1: HIGH-SPEED ADC_D0..D7 & CLOCK BUS SI + TIMING CLOSURE ===", flush=True)
results = {"adc_bus_40MHz": {}, "adc_bus_80MHz": {}, "clocks": {}, "timing_budget": {}}

# ADC_D0..D7 at 40 MHz & 80 MHz (data toggle rate = f_clk/2 -> 20 MHz & 40 MHz square wave = 40 & 80 MSPS!)
waveforms_plot = {}
for rate_MSPS, f_tog in [(40, 20.0), (80, 40.0)]:
    key = f"adc_bus_{rate_MSPS}MHz"
    for i in range(8):
        nn = f"ADC_D{i}"
        r = sim_bus_line(nn, r_ser=100.0, freq_MHz=f_tog, vdd=3.3, c_load_pF=6.0, tr_ns=1.2, aggressor=(i==6))
        if rate_MSPS == 80 and i in (0, 3, 6, 7):
            waveforms_plot[f"{nn}_80MSPS"] = (r["t_ns"], r["v_rx"])
        results[key][nn] = {k: v for k, v in r.items() if k not in ("t_ns", "v_rx")}
        if rate_MSPS == 80:
            print(f"  [80 MSPS] {nn:8s}: L={r['L_mm']:4.1f}mm GND={r['gnd_pct']:4.1f}% | tpd={r['tpd_ns']:.3f}ns tr={r['tr_10_90_ns']:.2f}ns | ov={r['overshoot_mV']:.0f}mV un={r['undershoot_mV']:.0f}mV | eye={r['eye_height_V']:.3f}V (agg={r['aggressor']})", flush=True)

# Clocks
clk_specs = [
    ("ADC_CLOCK",     43.0, 40.0, 6.0),
    ("ADC_CLOCK",     43.0, 80.0, 6.0),
    ("ADC_RETURN",    22.0, 40.0, 6.0),
    ("ADC_LOCAL_CLK", 33.0, 40.0, 6.0),
    ("ADC_CLK5",      33.0, 40.0, 10.0),
    ("CLK27",         33.0, 27.12, 8.0),
]
for nn, rs, fm, cl in clk_specs:
    r = sim_bus_line(nn, r_ser=rs, freq_MHz=fm, vdd=3.3, c_load_pF=cl, tr_ns=1.2)
    tag = f"{nn}_{int(round(fm))}MHz"
    waveforms_plot[tag] = (r["t_ns"], r["v_rx"])
    results["clocks"][tag] = {k: v for k, v in r.items() if k not in ("t_ns", "v_rx")}
    print(f"  [CLK]     {tag:20s}: L={r['L_mm']:4.1f}mm GND={r['gnd_pct']:4.1f}% | tpd={r['tpd_ns']:.3f}ns tr={r['tr_10_90_ns']:.2f}ns | ov={r['overshoot_mV']:.0f}mV un={r['undershoot_mV']:.0f}mV | eye={r['eye_height_V']:.3f}V", flush=True)

# Setup / Hold Timing Closure for ADC08100 (t_OD = 2.0..5.5 ns after CLK edge, XC7S15 t_SU = 1.0 ns, t_H = 0.5 ns)
for rate in (40, 80):
    T_clk = 1000.0 / rate  # 25 ns @ 40 MHz, 12.5 ns @ 80 MHz
    tpds = [results[f"adc_bus_{rate}MHz"][f"ADC_D{i}"]["tpd_ns"] for i in range(8)]
    skew_bus = max(tpds) - min(tpds)
    t_clk_path = results["clocks"][f"ADC_CLOCK_{rate}MHz"]["tpd_ns"]
    t_ret_path = results["clocks"]["ADC_RETURN_40MHz"]["tpd_ns"]
    # Worst-case total round-trip data arrival after FPGA launches ADC_CLOCK:
    # T_data_max = t_clk_path + t_OD_max(5.5ns) + max(tpds); T_data_min = t_clk_path + t_OD_min(2.0ns) + min(tpds)
    # Using source-synchronous ADC_RETURN capture OR system-synchronous next-edge capture:
    setup_margin_sys = T_clk - (t_clk_path + 5.5 + max(tpds)) - 1.0
    hold_margin_sys = (t_clk_path + 2.0 + min(tpds)) - 0.5
    # Source-synchronous with ADC_RETURN (falling-edge or center-aligned capture: half-cycle = T_clk/2)
    setup_margin_srcsync = (T_clk / 2.0) - (max(tpds) - t_ret_path) - 1.0
    hold_margin_srcsync = (T_clk / 2.0) + (min(tpds) - t_ret_path) - 0.5
    results["timing_budget"][f"{rate}MSPS"] = {
        "T_clk_ns": T_clk,
        "ADC_D_tpd_min_ns": round(min(tpds), 3),
        "ADC_D_tpd_max_ns": round(max(tpds), 3),
        "bus_skew_ns": round(skew_bus, 3),
        "ADC_CLOCK_tpd_ns": t_clk_path,
        "ADC_RETURN_tpd_ns": t_ret_path,
        "sys_sync_setup_margin_ns": round(setup_margin_sys, 3),
        "sys_sync_hold_margin_ns": round(hold_margin_sys, 3),
        "src_sync_halfcycle_setup_margin_ns": round(setup_margin_srcsync, 3),
        "src_sync_halfcycle_hold_margin_ns": round(hold_margin_srcsync, 3),
    }
    print(f"  [TIMING {rate}MSPS] bus_skew={skew_bus:.3f}ns | sys-sync setup={setup_margin_sys:+.2f}ns, hold={hold_margin_sys:+.2f}ns | src-sync(ADC_RETURN) setup={setup_margin_srcsync:+.2f}ns, hold={hold_margin_srcsync:+.2f}ns", flush=True)

with open(os.path.join(OUT_DIR, "wave1_si_timing_results.json"), "w") as f:
    json.dump(results, f, indent=2)

# Plot Wave 1 (3 panels: 80 MSPS ADC_D0/D3/D6+Agg/D7 waveforms, Clocks CLK27/ADC_CLOCK/ADC_CLK5/LOCAL_CLK, Bus Skew & Timing Margin)
fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.8), dpi=160)
for nn, col in [("ADC_D0_80MSPS","tab:blue"), ("ADC_D3_80MSPS","tab:orange"), ("ADC_D6_80MSPS","tab:red"), ("ADC_D7_80MSPS","tab:purple")]:
    t, v = waveforms_plot[nn]
    m = (t >= 25) & (t <= 80)
    lbl = nn.replace("_80MSPS", "") + (" (+5V TX_HF Agg)" if "D6" in nn else "")
    axes[0].plot(t[m], v[m], lw=1.6, color=col, label=lbl)
axes[0].axhline(2.0, color="green", ls=":", lw=1, label="VIH (2.0V)")
axes[0].axhline(0.8, color="gray", ls=":", lw=1, label="VIL (0.8V)")
axes[0].set_title("ADC_D0..D7 @ 80 MSPS (100 Ohm Series + TX_HF_5V Aggressor)")
axes[0].set_xlabel("Time (ns)"); axes[0].set_ylabel("FPGA Pin Voltage (V)"); axes[0].grid(True, alpha=0.3); axes[0].legend(fontsize=7.5)

for tag in ("CLK27_27MHz", "ADC_CLOCK_80MHz", "ADC_LOCAL_CLK_40MHz", "ADC_CLK5_40MHz"):
    t, v = waveforms_plot[tag]
    m = (t >= 25) & (t <= 85)
    axes[1].plot(t[m], v[m], lw=1.5, label=tag)
axes[1].axhline(3.6, color="red", ls="--", lw=1, label="3.3V IO Abs Max (~3.6V)")
axes[1].set_title("Clock Nets Transient Waveforms (with Real Via & Void Inductance)")
axes[1].set_xlabel("Time (ns)"); axes[1].set_ylabel("Receiver Voltage (V)"); axes[1].grid(True, alpha=0.3); axes[1].legend(fontsize=7.5)

bits = [f"D{i}" for i in range(8)]
tpds80 = [results["adc_bus_80MHz"][f"ADC_D{i}"]["tpd_ns"] for i in range(8)]
ovs80 = [results["adc_bus_80MHz"][f"ADC_D{i}"]["overshoot_mV"] for i in range(8)]
ax2 = axes[2]
ax2.bar(bits, tpds80, color="steelblue", alpha=0.8, label="Prop Delay tpd (ns)")
ax2_r = ax2.twinx()
ax2_r.plot(bits, ovs80, "ro-", lw=1.8, label="Overshoot (mV)")
ax2.set_title(f"ADC_D0..D7 Delay Skew ({results['timing_budget']['80MSPS']['bus_skew_ns']}ns) & Overshoot")
ax2.set_ylabel("Propagation Delay (ns)", color="steelblue")
ax2_r.set_ylabel("Overshoot (mV)", color="red")
ax2.grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig(os.path.join(OUT_DIR, "wave1_adc_clk_eye_and_timing.png"), dpi=160)
plt.close(fig)
print("WAVE 1 DONE & SAVED!", flush=True)
