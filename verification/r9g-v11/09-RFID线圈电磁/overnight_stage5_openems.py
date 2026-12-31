"""
Overnight Stage 5 (FIXED v2): Real 3D Full-Wave FDTD (openEMS v0.0.35) Cross-Verification of HF_WIND!
- Snaps ALL 27 HF_WIND copper segments + vias cleanly to the FDTD grid (ZERO dropped primitives!).
- Uses R_port = 150 Ohm (exact same Z11(f) = V/I, 3x faster L/R ringdown to -50 dB!).
- Runs:
  1) Free FR-4 (no adjacent PCB Cu), Dk = 4.2
  2) With 6-layer adjacent PCB Cu, Dk = 3.9 / 4.2 / 4.6 (JLCPCB free TG135 Dk tolerance)
  3) Fine mesh convergence check at Dk = 4.2 with PCB Cu!
"""
import os, sys, json, math, time, shutil
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from CSXCAD import ContinuousStructure
from openEMS import openEMS

OUT_DIR = "/var/tmp/r9g-em-coil/overnight_results"
WORK_DIR = "/var/tmp/r9g-em-coil/openems_work_v2"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)

with open("/var/tmp/r9g-em-coil/v11_coil_and_copper_geom.json") as f:
    G = json.load(f)

N_THREADS = int(os.environ.get("OPENEMS_THREADS", "16"))

def run_hf_wind_fullwave(tag, dk=4.2, mesh_mm=0.45, with_pcb_cu=True, max_ts=220000):
    t0 = time.time()
    sim_dir = os.path.join(WORK_DIR, tag)
    if os.path.exists(sim_dir):
        shutil.rmtree(sim_dir)
    os.makedirs(sim_dir, exist_ok=True)

    f0 = 110e6
    fc = 100e6  # clean broadband 10 MHz - 210 MHz
    FDTD = openEMS(NrTS=max_ts, EndCriteria=1e-5)
    FDTD.SetGaussExcite(f0, fc)
    FDTD.SetBoundaryCond(["PML_8"] * 6)

    CSX = ContinuousStructure()
    FDTD.SetCSX(CSX)
    mesh = CSX.GetGrid()
    mesh.SetDeltaUnit(1e-3)  # mm

    # Substrate FR-4: X in [0, 88], Y in [20, 56], Z in [-0.7692, +0.7692]
    sub = CSX.AddMaterial("FR4", epsilon=dk, kappa=0.0)
    sub.AddBox([0.0, 20.0, -0.7692], [88.0, 56.0, 0.7692], priority=1)

    cu = CSX.AddMetal("Copper")
    edges = G["coils"]["HF_WIND"]["edges"]
    p_start = np.array(edges[0][0]) * 1e3
    p_end = np.array(edges[-1][1]) * 1e3

    # Snap every segment endpoint cleanly onto a uniform mesh_mm grid so EVERY trace and via is 100% watertight!
    def snap(val):
        return round(round(val / mesh_mm) * mesh_mm, 3)

    z_top = 0.7692
    z_bot = -0.7692
    hw = max(0.25, 0.55 * mesh_mm)  # guaranteed >= 1 cell width so ZERO unused primitives!

    for a, b, w_m, is_via in edges:
        a_mm = np.array(a) * 1e3
        b_mm = np.array(b) * 1e3
        if is_via:
            vx = snap(0.5 * (a_mm[0] + b_mm[0]))
            vy = snap(0.5 * (a_mm[1] + b_mm[1]))
            cu.AddBox([vx - hw, vy - hw, z_bot], [vx + hw, vy + hw, z_top], priority=10)
        else:
            x1, y1 = snap(a_mm[0]), snap(a_mm[1])
            x2, y2 = snap(b_mm[0]), snap(b_mm[1])
            z = z_top if a_mm[2] > 0 else z_bot
            # Add explicit overlapping corner pads (hw x hw) + trace box so orthogonal turns are 100% connected!
            cu.AddBox([min(x1, x2) - hw, min(y1, y2) - hw, z],
                      [max(x1, x2) + hw, max(y1, y2) + hw, z], priority=10)

    # Feed stub & 150 Ohm lumped port closing the gap between p_start and p_end
    xs, ys = snap(p_start[0]), snap(p_start[1])
    xe, ye = snap(p_end[0]), snap(p_end[1])
    # Horizontal stub from (xs, ys) to (xe, ys), then vertical port from (xe, ys) to (xe, ye)
    cu.AddBox([min(xs, xe) - hw, ys - hw, z_top], [max(xs, xe) + hw, ys + hw, z_top], priority=10)
    py0, py1 = sorted([ys, ye])
    if abs(py1 - py0) < mesh_mm:
        py1 = round(py0 + 2 * mesh_mm, 3)
    port = FDTD.AddLumpedPort(1, 150.0, [xe - hw, py0, z_top], [xe + hw, py1, z_top], "y", excite=1.0, priority=15)

    if with_pcb_cu:
        for z_pl in (z_top, 0.6348, 0.0696, -0.0696, -0.6348, z_bot):
            cu.AddBox([47.0, 20.0, z_pl], [86.0, 53.0, z_pl], priority=5)
            cu.AddBox([42.8, 20.0, z_pl], [47.0, 47.5, z_pl], priority=5)

    # Uniform exact mesh_mm grid over coil + smooth graded air padding
    xl_core = [round(v, 3) for v in np.arange(0.0, 48.0 + 0.5*mesh_mm, mesh_mm)]
    yl_core = [round(v, 3) for v in np.arange(26.0, 55.0 + 0.5*mesh_mm, mesh_mm)]
    xl = [-round(v, 2) for v in reversed(np.geomspace(mesh_mm*1.5, 25.0, 10))] + xl_core + [round(48.0 + v, 2) for v in np.geomspace(mesh_mm*1.5, 62.0, 14)]
    yl = [round(26.0 - v, 2) for v in reversed(np.geomspace(mesh_mm*1.5, 32.0, 11))] + yl_core + [round(55.0 + v, 2) for v in np.geomspace(mesh_mm*1.5, 26.0, 10)]
    zl_core = [-0.7692, -0.6348, -0.35, -0.0696, 0.0696, 0.35, 0.6348, 0.7692]
    zl = [round(-0.7692 - v, 3) for v in reversed(np.geomspace(0.45, 28.0, 11))] + zl_core + [round(0.7692 + v, 3) for v in np.geomspace(0.45, 28.0, 11)]

    mesh.AddLine("x", sorted(set(xl)))
    mesh.AddLine("y", sorted(set(yl)))
    mesh.AddLine("z", sorted(set(zl)))
    mesh.SmoothMeshLines("x", 3.5, 1.35)
    mesh.SmoothMeshLines("y", 3.5, 1.35)
    mesh.SmoothMeshLines("z", 3.5, 1.35)

    n_cells = len(mesh.GetLines("x")) * len(mesh.GetLines("y")) * len(mesh.GetLines("z"))
    print(f"  [openEMS v2 {tag}] grid={len(mesh.GetLines('x'))}x{len(mesh.GetLines('y'))}x{len(mesh.GetLines('z'))} ({n_cells/1e6:.2f}M cells), dk={dk}, threads={N_THREADS}...", flush=True)
    FDTD.Run(sim_dir, verbose=1, numThreads=N_THREADS)

    freqs = np.linspace(10e6, 200e6, 381)
    port.CalcPort(sim_dir, freqs)
    Z11 = port.uf_tot / port.if_tot

    idx_1356 = int(np.argmin(np.abs(freqs - 13.56e6)))
    L_1356_uH = float(Z11[idx_1356].imag / (2*math.pi*freqs[idx_1356]) * 1e6)
    imZ = Z11.imag
    srf_MHz = None
    for i in range(10, len(freqs)-1):
        if imZ[i] > 0 and imZ[i+1] <= 0:
            frac = imZ[i] / (imZ[i] - imZ[i+1])
            srf_MHz = float((freqs[i] + frac*(freqs[i+1] - freqs[i])) / 1e6)
            break
    Cp_pF = (1.0 / ((2*math.pi*srf_MHz*1e6)**2 * (L_1356_uH*1e-6)) * 1e12) if (srf_MHz and L_1356_uH > 0) else None
    el = time.time() - t0
    print(f"  [openEMS v2 {tag}] DONE in {el:.1f}s: L(13.56MHz)={L_1356_uH:.4f} uH, R(13.56MHz)={Z11[idx_1356].real:.2f} Ohm, SRF={srf_MHz} MHz, Cp_3D={Cp_pF} pF", flush=True)
    return {
        "tag": tag, "dk": dk, "mesh_mm": mesh_mm, "with_pcb_cu": with_pcb_cu,
        "cells_M": round(n_cells/1e6, 3), "elapsed_s": round(el, 1),
        "L_13p56MHz_uH": round(L_1356_uH, 4),
        "R_13p56MHz_ohm": round(float(Z11[idx_1356].real), 3),
        "SRF_MHz": round(srf_MHz, 2) if srf_MHz else None,
        "Cp_3D_pF": round(Cp_pF, 2) if Cp_pF else None,
        "freqs_MHz": (freqs/1e6).tolist(),
        "Z11_real": Z11.real.tolist(),
        "Z11_imag": Z11.imag.tolist(),
    }

def main():
    print("\n================ STAGE 5 (v2 WATERTIGHT): 3D FULL-WAVE OPENEMS HF_WIND ================", flush=True)
    res_list = []
    # 1. Free FR-4 (no Cu)
    res_list.append(run_hf_wind_fullwave("hf_fw_nocu_dk42", dk=4.2, mesh_mm=0.50, with_pcb_cu=False, max_ts=180000))
    # Save incremental checkpoint right after run 1!
    def save_ckpt(rl):
        summary = [{k: v for k, v in r.items() if k not in ("freqs_MHz", "Z11_real", "Z11_imag")} for r in rl]
        with open(os.path.join(OUT_DIR, "stage5_openems_hf_fullwave.json"), "w") as f:
            json.dump({"summary": summary, "curves": rl}, f, indent=2)
    save_ckpt(res_list)

    # 2. With 6-layer adjacent PCB Cu across free FR-4 Dk = 3.9, 4.2, 4.6
    for dk in (3.9, 4.2, 4.6):
        res_list.append(run_hf_wind_fullwave(f"hf_fw_cu_dk{int(dk*10)}", dk=dk, mesh_mm=0.50, with_pcb_cu=True, max_ts=180000))
        save_ckpt(res_list)

    # 3. Finer mesh convergence check (0.35 mm) at Dk = 4.2 with PCB Cu
    res_list.append(run_hf_wind_fullwave("hf_fw_cu_dk42_fine", dk=4.2, mesh_mm=0.35, with_pcb_cu=True, max_ts=200000))
    save_ckpt(res_list)

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 4.8), dpi=160)
    for r in res_list:
        f = np.array(r["freqs_MHz"])
        zre = np.array(r["Z11_real"]); zim = np.array(r["Z11_imag"])
        zmag = np.hypot(zre, zim)
        lbl = f"{r['tag']} (L={r['L_13p56MHz_uH']:.3f}uH, SRF={r['SRF_MHz']}MHz)"
        axes[0].semilogy(f, np.maximum(zmag, 1.0), lw=1.6, label=lbl)
        axes[1].plot(f, zim, lw=1.6, label=lbl)
    axes[0].axvline(13.56, color="green", ls=":", label="13.56 MHz")
    axes[0].set_title("HF_WIND 3D Full-Wave |Z11(f)| (openEMS FDTD)")
    axes[0].set_xlabel("Frequency (MHz)"); axes[0].set_ylabel("|Z11| (Ohm)"); axes[0].grid(True, which="both", alpha=0.3); axes[0].legend(fontsize=7.5)

    axes[1].axhline(0, color="black", lw=1); axes[1].axvline(13.56, color="green", ls=":")
    axes[1].set_ylim(-1500, 1500)
    axes[1].set_title("HF_WIND 3D Full-Wave Reactance Im(Z11) -> SRF Zero Crossing")
    axes[1].set_xlabel("Frequency (MHz)"); axes[1].set_ylabel("Im(Z11) (Ohm)"); axes[1].grid(True, alpha=0.3); axes[1].legend(fontsize=7.5)

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "stage5_openems_hf_srf_and_dk.png"), dpi=160)
    plt.close(fig)
    print("Stage 5 v2 openEMS 3D Full-Wave ALL DONE & SAVED!", flush=True)

if __name__ == "__main__":
    main()
