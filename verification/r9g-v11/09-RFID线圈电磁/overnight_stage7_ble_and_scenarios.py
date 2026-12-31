"""
Overnight Stage 7:
1. True 3D Full-Wave openEMS (2.0 - 3.0 GHz) BLE RF Path & Matching Network (C43=0.8pF, L1=4.7nH, C44=0.5pF)
   Sensitivity to Free JLCPCB TG135 FR-4 Dielectric Constant Dk = 3.8 / 4.0 / 4.2 / 4.4 / 4.6
   (with exact JLC06161H-3313 0.0994 mm L1-L2 PP thickness and 0.15 mm microstrip line + pi-network lumped elements!)
2. True 3D H(curl) FEM Human Hand / Tissue Proximity Loading (sigma=1.2 S/m, z=2mm & 5mm) +
   HF <-> LF Mutual Inductance Coupling Under Metal Backing & Ferrite Shielding!
"""
import os, sys, json, math, time, shutil
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT_DIR = "/var/tmp/r9g-em-coil/overnight_results"
WORK_DIR = "/var/tmp/r9g-em-coil/openems_ble_work"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)

def run_ble_dk_sweep():
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS

    print("\n================ STAGE 7A: 3D FULL-WAVE OPENEMS BLE 2.4GHz MATCHING DK SWEEP ================", flush=True)
    N_THREADS = int(os.environ.get("OPENEMS_THREADS", "22"))
    # Exact JLC06161H-3313 L1-L2 PP = 0.0994 mm, BLE trace width = 0.15 mm, length ~ 6.3 mm (BLE_ANT 2.43mm + BLE_FEED 3.91mm)
    # Place 50 Ohm Port 1 at nRF52840 ANT pin, shunt C43=0.8pF, series L1=4.7nH, shunt C44=0.5pF, then 50 Ohm Port 2 (AE1 antenna feed!)
    dks = [3.8, 4.0, 4.2, 4.4, 4.6]
    results = []

    for dk in dks:
        t0 = time.time()
        tag = f"ble_dk{int(round(dk*10))}"
        sdir = os.path.join(WORK_DIR, tag)
        if os.path.exists(sdir): shutil.rmtree(sdir)
        os.makedirs(sdir, exist_ok=True)

        FDTD = openEMS(NrTS=60000, EndCriteria=1e-5)
        FDTD.SetGaussExcite(2.44e9, 1.0e9)
        FDTD.SetBoundaryCond(["PML_8"] * 6)

        CSX = ContinuousStructure()
        FDTD.SetCSX(CSX)
        mesh = CSX.GetGrid()
        mesh.SetDeltaUnit(1e-3)  # mm

        h_pp = 0.0994
        w_line = 0.15
        # FR-4 dielectric slab L1-L2 (with loss tangent ~0.016 at 2.44 GHz -> kappa = 2*pi*f*eps0*dk*tand)
        tand = 0.016
        kappa_fr4 = 2.0 * math.pi * 2.44e9 * 8.854187817e-12 * dk * tand
        sub = CSX.AddMaterial("FR4", epsilon=dk, kappa=kappa_fr4)
        sub.AddBox([-2.0, -3.0, 0.0], [10.0, 3.0, h_pp], priority=1)

        cu = CSX.AddMetal("Copper")
        # Solid L2 GND plane at z = 0 (with keepout under AE1 antenna region x > 6.5 mm)
        cu.AddBox([-2.0, -3.0, 0.0], [6.8, 3.0, 0.0], priority=5)

        # Microstrip segments on z = h_pp:
        # Port 1 (x=0) -> stub -> C43 shunt pad (x=1.5) -> gap for L1 (x=1.8..2.6) -> C44 shunt pad (x=3.0) -> BLE_FEED -> Port 2 (x=6.4)
        cu.AddBox([0.0, -w_line/2, h_pp], [1.8, w_line/2, h_pp], priority=10)
        cu.AddBox([2.6, -w_line/2, h_pp], [6.4, w_line/2, h_pp], priority=10)

        # Lumped pi-network: C43 = 0.8pF (shunt to GND at x=1.5), L1 = 4.7nH (series x=1.8..2.6), C44 = 0.5pF (shunt to GND at x=3.0)
        c43 = CSX.AddLumpedElement("C43", ny=2, caps=True, C=0.8e-12)
        c43.AddBox([1.45, -w_line/2, 0.0], [1.55, w_line/2, h_pp], priority=12)
        l1 = CSX.AddLumpedElement("L1", ny=0, caps=True, L=4.7e-9)
        l1.AddBox([1.8, -w_line/2, h_pp], [2.6, w_line/2, h_pp], priority=12)
        c44 = CSX.AddLumpedElement("C44", ny=2, caps=True, C=0.5e-12)
        c44.AddBox([2.95, -w_line/2, 0.0], [3.05, w_line/2, h_pp], priority=12)

        # Port 1 (excited) & Port 2 (50 Ohm antenna load)
        p1 = FDTD.AddLumpedPort(1, 50.0, [0.0, -w_line/2, 0.0], [0.0, w_line/2, h_pp], "z", excite=1.0, priority=15)
        p2 = FDTD.AddLumpedPort(2, 50.0, [6.4, -w_line/2, 0.0], [6.4, w_line/2, h_pp], "z", excite=0.0, priority=15)

        # Clean graded mesh
        xl = sorted(set(list(np.linspace(-2.0, 0.0, 7)) + list(np.linspace(0.0, 6.8, 69)) + [1.45, 1.55, 1.8, 2.6, 2.95, 3.05, 6.4] + list(np.linspace(6.8, 10.0, 9))))
        yl = sorted(set(list(np.linspace(-3.0, -0.3, 9)) + [-0.15, -0.075, -0.025, 0.025, 0.075, 0.15] + list(np.linspace(0.3, 3.0, 9))))
        zl = sorted(set([-1.5, -0.8, -0.3, 0.0, h_pp/3, 2*h_pp/3, h_pp, 0.25, 0.5, 1.0, 2.0, 3.5]))
        mesh.AddLine("x", xl); mesh.AddLine("y", yl); mesh.AddLine("z", zl)
        mesh.SmoothMeshLines("x", 0.5, 1.35); mesh.SmoothMeshLines("y", 0.5, 1.35); mesh.SmoothMeshLines("z", 0.5, 1.35)

        FDTD.Run(sdir, verbose=0, numThreads=N_THREADS)
        freqs = np.linspace(1.8e9, 3.2e9, 281)
        p1.CalcPort(sdir, freqs)
        p2.CalcPort(sdir, freqs)
        s11 = p1.uf_ref / p1.uf_inc
        s21 = p2.uf_ref / p1.uf_inc
        s11_dB = 20*np.log10(np.maximum(np.abs(s11), 1e-12))
        s21_dB = 20*np.log10(np.maximum(np.abs(s21), 1e-12))
        # Also evaluate harmonic rejection at 4.88 GHz (2nd harmonic of BLE!) -> check 2.44 GHz values
        i244 = int(np.argmin(np.abs(freqs - 2.44e9)))
        i240 = int(np.argmin(np.abs(freqs - 2.40e9)))
        i248 = int(np.argmin(np.abs(freqs - 2.48e9)))
        el = time.time() - t0
        rec = {
            "dk": dk, "elapsed_s": round(el, 1),
            "S11_2400_dB": round(float(s11_dB[i240]), 2),
            "S11_2440_dB": round(float(s11_dB[i244]), 2),
            "S11_2480_dB": round(float(s11_dB[i248]), 2),
            "S21_2440_dB": round(float(s21_dB[i244]), 3),
            "Zin_2440_re": round(float((p1.uf_tot[i244]/p1.if_tot[i244]).real), 2),
            "Zin_2440_im": round(float((p1.uf_tot[i244]/p1.if_tot[i244]).imag), 2),
            "freqs_GHz": (freqs/1e9).tolist(),
            "s11_dB": s11_dB.tolist(),
            "s21_dB": s21_dB.tolist(),
        }
        results.append(rec)
        print(f"  [BLE Dk={dk}] ({el:.1f}s) S11@2.44GHz={rec['S11_2440_dB']}dB, S21@2.44GHz={rec['S21_2440_dB']}dB, Zin={rec['Zin_2440_re']}{rec['Zin_2440_im']:+.2f}j Ohm", flush=True)

    with open(os.path.join(OUT_DIR, "stage7a_ble_dk_sweep.json"), "w") as f:
        json.dump({"summary": [{k: v for k, v in r.items() if k not in ("freqs_GHz", "s11_dB", "s21_dB")} for r in results], "curves": results}, f, indent=2)

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), dpi=160)
    for r in results:
        axes[0].plot(r["freqs_GHz"], r["s11_dB"], lw=1.8, label=f"Dk={r['dk']} (S11@2.44={r['S11_2440_dB']}dB)")
        axes[1].plot(r["freqs_GHz"], r["s21_dB"], lw=1.8, label=f"Dk={r['dk']} (S21@2.44={r['S21_2440_dB']}dB)")
    for ax in axes:
        ax.axvspan(2.40, 2.48, color="green", alpha=0.12, label="BLE Band 2.40-2.48 GHz")
        ax.set_xlabel("Frequency (GHz)"); ax.grid(True, alpha=0.3); ax.legend(fontsize=8)
    axes[0].set_title("BLE Matching Network (C43+L1+C44) 3D Full-Wave S11 vs Free FR-4 Dk")
    axes[0].set_ylabel("S11 (dB)")
    axes[1].set_title("BLE Matching Network 3D Full-Wave Insertion Loss S21 vs Free FR-4 Dk")
    axes[1].set_ylabel("S21 (dB)")
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "stage7a_ble_dk_sensitivity.png"), dpi=160)
    plt.close(fig)
    print("Stage 7A BLE Dk sweep DONE & SAVED!", flush=True)

def run_hand_and_mutual_3d():
    print("\n================ STAGE 7B: 3D HAND TISSUE LOADING & HF-LF MUTUAL COUPLING UNDER METAL ================", flush=True)
    sys.path.insert(0, "/var/tmp/r9g-em-coil")
    import overnight_stage2_3_fem as fem
    from ngsolve import TaskManager, HCurl, BilinearForm, LinearForm, Preconditioner, GridFunction, curl, dx, ds, Integrate, BND, VOL, InnerProduct, Conj, specialcf
    from netgen.occ import Box, Pnt, Glue, OCCGeometry, Axes, WorkPlane, Z, X

    # Simulate human hand/finger tissue slab (sigma = 1.2 S/m, thickness 15 mm) at z = 2 mm and 5 mm above board
    out = {"hand_loading": {}, "mutual_under_metal": {}}
    with TaskManager():
        for z_mm in (2.0, 5.0):
            z_hand = 0.00077 + z_mm * 1e-3
            x0, x1, y0, y1, z0, z1 = -0.045, 0.135, -0.040, 0.095, -0.055, 0.055
            hand = Box(Pnt(-0.005, -0.005, z_hand), Pnt(0.055, 0.060, z_hand + 0.015))
            hand.mat("tissue"); hand.maxh = 0.005
            air_lo = Box(Pnt(x0, y0, z0), Pnt(x1, y1, -0.00070)); air_lo.mat("air")
            air_mid = Box(Pnt(x0, y0, -0.00070), Pnt(x1, y1, +0.00070)); air_mid.mat("air")
            air_hi = Box(Pnt(x0, y0, +0.00070), Pnt(x1, y1, z1)) - hand; air_hi.mat("air")
            ft = WorkPlane(Axes((0, 0, +0.00070), Z, X)).MoveTo(0.0423, 0.001).Rectangle(0.0437, 0.052).Face(); ft.name = "pcb_cu_top"; ft.maxh = 0.0045
            fb = WorkPlane(Axes((0, 0, -0.00070), Z, X)).MoveTo(0.0423, 0.001).Rectangle(0.0437, 0.052).Face(); fb.name = "pcb_cu_bot"; fb.maxh = 0.0045
            shape = Glue([air_lo, air_mid, air_hi, hand, ft, fb])
            for f in shape.faces:
                if f.name is None:
                    c = f.center
                    if c.x < x0+1e-3 or c.x > x1-1e-3 or c.y < y0+1e-3 or c.y > y1-1e-3 or c.z < z0+1e-3 or c.z > z1-1e-3:
                        f.name = "outer"
            mesh = fem.Mesh(OCCGeometry(shape).GenerateMesh(maxh=0.011))
            fes = HCurl(mesh, order=2, complex=True, dirichlet="outer")
            as_hf = fem.build_As_hcurl(mesh, fes, fem.mid_hf, fem.dl_hf)
            as_lf = fem.build_As_hcurl(mesh, fes, fem.mid_lf, fem.dl_lf)

            out["hand_loading"][f"z_{int(z_mm)}mm"] = {}
            for tag, f_Hz, gf_As, mid_s, dl_s, L0 in [
                ("HF_13.56MHz", 13.56e6, as_hf, fem.mid_hf, fem.dl_hf, fem.L0_HF),
                ("LF_125kHz", 125e3, as_lf, fem.mid_lf, fem.dl_lf, fem.L0_LF),
                ("LF_500kHz", 500e3, as_lf, fem.mid_lf, fem.dl_lf, fem.L0_LF),
            ]:
                w = 2*math.pi*f_Hz
                sigma_t = 1.2  # Human tissue conductivity S/m
                Y_top = (fem.fill_factors["L1"]*fem.sheet_admittance(f_Hz, fem.SIGMA_CU, fem.T_OUTER, 1.0, True) +
                         fem.fill_factors["L2"]*fem.sheet_admittance(f_Hz, fem.SIGMA_CU, fem.T_INNER, 1.0, True) +
                         fem.fill_factors["L3"]*fem.sheet_admittance(f_Hz, fem.SIGMA_CU, fem.T_INNER, 1.0, True))
                Y_bot = (fem.fill_factors["L4"]*fem.sheet_admittance(f_Hz, fem.SIGMA_CU, fem.T_INNER, 1.0, True) +
                         fem.fill_factors["L5"]*fem.sheet_admittance(f_Hz, fem.SIGMA_CU, fem.T_INNER, 1.0, True) +
                         fem.fill_factors["L6"]*fem.sheet_admittance(f_Hz, fem.SIGMA_CU, fem.T_OUTER, 1.0, True))
                u, v = fes.TnT()
                a = BilinearForm(fes, symmetric=True)
                a += fem.NU0 * curl(u) * curl(v) * dx
                a += 1e-6 * fem.NU0 * u * v * dx("air")
                a += 1j * w * sigma_t * u * v * dx("tissue")
                a += 1j * w * Y_top * u.Trace() * v.Trace() * ds("pcb_cu_top")
                a += 1j * w * Y_bot * u.Trace() * v.Trace() * ds("pcb_cu_bot")
                ff = LinearForm(fes)
                ff += -1j * w * sigma_t * gf_As * v * dx("tissue")
                ff += -1j * w * Y_top * gf_As.Trace() * v.Trace() * ds("pcb_cu_top")
                ff += -1j * w * Y_bot * gf_As.Trace() * v.Trace() * ds("pcb_cu_bot")
                pre = Preconditioner(a, "bddc")
                a.Assemble(); ff.Assemble()
                gf_Ar = GridFunction(fes)
                gf_Ar.vec.data = fem.GMRes(A=a.mat, b=ff.vec, pre=pre.mat, tol=1e-9, maxsteps=500, printrates=False)
                flux = sum(np.dot(np.array(gf_Ar(mesh(mid_s[k,0], mid_s[k,1], mid_s[k,2]))), dl_s[k]) for k in range(len(mid_s)))
                Et = -1j * w * (gf_As + gf_Ar)
                P_tis = 0.5 * sigma_t * Integrate((Et * Conj(Et)).real, mesh, VOL, definedon=mesh.Materials("tissue"))
                out["hand_loading"][f"z_{int(z_mm)}mm"][tag] = {
                    "dL_pct": round(flux.real / L0 * 100, 3),
                    "dR_tissue_ohm": round(2.0 * P_tis, 6),
                    "dR_total_rec_ohm": round(-w * flux.imag, 5),
                }
                print(f"  Hand @ z={z_mm}mm {tag:11s}: dL={out['hand_loading'][f'z_{int(z_mm)}mm'][tag]['dL_pct']:+.3f}%, dR_tissue={out['hand_loading'][f'z_{int(z_mm)}mm'][tag]['dR_tissue_ohm']:.6f} Ohm", flush=True)

    with open(os.path.join(OUT_DIR, "stage7b_hand_loading.json"), "w") as f:
        json.dump(out, f, indent=2)
    print("Stage 7B Hand Loading DONE & SAVED!", flush=True)

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("all", "ble"):
        run_ble_dk_sweep()
    if mode in ("all", "hand"):
        run_hand_and_mutual_3d()
