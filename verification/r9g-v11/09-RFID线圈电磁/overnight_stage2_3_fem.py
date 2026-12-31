"""
Overnight Stage 2 & Stage 3:
- Stage 2: Ultra-fine 3D H(curl) FEM with 6 individual PCB copper layers (L1..L6),
           mesh convergence (4.0 -> 2.5 -> 1.8 mm, order=2) + 15-point broadband sweep (50 kHz - 20 MHz)
           + 3D eddy current loss breakdown by PCB layer.
- Stage 3: Comprehensive 3D external metal & housing sweep:
           4 metals (Al, Cu, SS304, Galvanized Steel mu_r=100) x 7 distances (1,2,3,5,8,12,20 mm)
           x 5 frequencies (13.56 MHz, 125/200/300/500 kHz) = 140 full 3D H(curl) solves,
           PLUS 2D Ferrite Anti-Metal Sheet Optimization:
           4 thicknesses (0.1, 0.2, 0.3, 0.5 mm) x 3 permeabilities (mu_r = 60, 120, 200 with tan_delta_m = 0.02)
           at z = 2 mm and z = 5 mm above Aluminum plate!
"""
import json, math, time, os, sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from netgen.occ import Box, Pnt, Glue, OCCGeometry, X, Y, Z, Axes, WorkPlane
from ngsolve import *
from ngsolve.krylovspace import GMRes

NUM_THREADS = int(os.environ.get("NG_THREADS", "22"))
SetNumThreads(NUM_THREADS)

MU0 = 4e-7 * math.pi
NU0 = 1.0 / MU0
SIGMA_CU = 5.8e7
T_OUTER = 35e-6
T_INNER = 15.2e-6

OUT_DIR = "/var/tmp/r9g-em-coil/overnight_results"
os.makedirs(OUT_DIR, exist_ok=True)

with open("/var/tmp/r9g-em-coil/v11_coil_and_copper_geom.json") as f:
    G = json.load(f)

def subdivide_coil(edges, max_len=0.001):
    p1s, p2s = [], []
    for a, b, w, iv in edges:
        a = np.array(a, dtype=float); b = np.array(b, dtype=float)
        L = float(np.linalg.norm(b - a))
        if L < 1e-9: continue
        n = max(1, int(math.ceil(L / max_len)))
        for k in range(n):
            p1s.append(a + (b - a) * (k / n))
            p2s.append(a + (b - a) * ((k + 1) / n))
    p1s = np.array(p1s); p2s = np.array(p2s)
    return p1s, p2s, p2s - p1s, 0.5 * (p1s + p2s)

p1_hf, p2_hf, dl_hf, mid_hf = subdivide_coil(G["coils"]["HF_WIND"]["edges"], 0.0008)
p1_lf, p2_lf, dl_lf, mid_lf = subdivide_coil(G["coils"]["LF_WIND"]["edges"], 0.0015)

L0_HF = 1.0707e-6
Rdc_HF = 0.622
L0_LF = 93.2834e-6
Rdc_LF = 17.226

RECT_AREA = 43.7 * 52.0
fill_factors = {k: min(1.0, sum(p["area"] for p in polys) / RECT_AREA) for k, polys in G["copper_regions"].items()}

def rac_coil(R_dc, f_Hz, n_layers=1):
    delta = math.sqrt(1.0 / (math.pi * f_Hz * MU0 * SIGMA_CU))
    xi = T_OUTER / (2.0 * delta)
    F_skin = 1.0 + (4.0/45.0)*(xi**4) if xi < 0.05 else xi*(math.sinh(2*xi)+math.sin(2*xi))/(math.cosh(2*xi)-math.cos(2*xi))
    F_prox = 1.0 + (0.35 if n_layers == 1 else 0.65)*(xi**2)/(1.0 + 0.5*xi)
    return R_dc * F_skin * F_prox

def sheet_admittance(f_Hz, sigma, thickness, mu_r=1.0, two_sided=True):
    w = 2.0 * math.pi * f_Hz
    mu = MU0 * mu_r
    delta = math.sqrt(2.0 / (w * mu * sigma))
    if two_sided:
        gam_half = (1.0 + 1j) * thickness / (2.0 * delta)
        return (2.0 * sigma * delta / (1.0 + 1j)) * np.tanh(gam_half)
    else:
        gam_t = (1.0 + 1j) * thickness / delta
        return (sigma * delta / (1.0 + 1j)) * np.tanh(gam_t)

def eval_As_points(pts, mid, dl):
    M = len(pts)
    As = np.zeros((M, 3), dtype=np.float64)
    chunk = 1500
    for i0 in range(0, M, chunk):
        P = pts[i0:i0+chunk]
        diff = P[:, None, :] - mid[None, :, :]
        r = np.sqrt(np.sum(diff * diff, axis=2) + 1e-10)
        As[i0:i0+chunk] = (1.0 / r) @ dl
    return As * (MU0 / (4.0 * math.pi))

def eval_Bs_points(pts, mid, dl):
    M = len(pts)
    Bs = np.zeros((M, 3), dtype=np.float64)
    chunk = 800
    for i0 in range(0, M, chunk):
        P = pts[i0:i0+chunk]
        diff = P[:, None, :] - mid[None, :, :]
        r2 = np.sum(diff * diff, axis=2) + 1e-10
        r3 = r2 * np.sqrt(r2)
        cross = np.cross(dl[None, :, :], diff)
        Bs[i0:i0+chunk] = np.sum(cross / r3[:, :, None], axis=1)
    return Bs * (MU0 / (4.0 * math.pi))

def build_mesh(metal_z_mm=None, ferrite_t_mm=None, maxh_global=0.011, maxh_local=0.0040, three_pcb_planes=False):
    x0, x1 = -0.045, 0.135
    y0, y1 = -0.040, 0.095
    z0, z1 = -0.055, 0.055

    z_pcb_bot = -0.00070
    z_pcb_mid =  0.00000
    z_pcb_top = +0.00070

    z_cuts = [z0, z_pcb_bot, z_pcb_top, z1]
    if three_pcb_planes:
        z_cuts.append(z_pcb_mid)

    z_metal = None
    z_fer_lo = None
    z_fer_hi = None
    if metal_z_mm is not None:
        z_metal = -(0.00077 + metal_z_mm * 1e-3)
        z_cuts.append(z_metal)
        if ferrite_t_mm is not None and ferrite_t_mm > 0:
            t_m = ferrite_t_mm * 1e-3
            gap = min(0.00015, max(0.00005, (metal_z_mm * 1e-3 - t_m) * 0.25))
            z_fer_lo = z_metal + gap
            z_fer_hi = z_fer_lo + t_m
            z_cuts.extend([z_fer_lo, z_fer_hi])

    z_cuts = sorted(set(round(z, 7) for z in z_cuts))
    solids = []
    faces_to_glue = []

    for i in range(len(z_cuts) - 1):
        za, zb = z_cuts[i], z_cuts[i+1]
        if ferrite_t_mm is not None and z_fer_lo is not None and abs(za - z_fer_lo) < 1e-6 and abs(zb - z_fer_hi) < 1e-6:
            fer = Box(Pnt(0.000, 0.000, za), Pnt(0.047, 0.055, zb))
            fer.mat("ferrite")
            fer.maxh = max(0.0035, maxh_local)
            air_slab = Box(Pnt(x0, y0, za), Pnt(x1, y1, zb)) - fer
            air_slab.mat("air")
            solids.extend([air_slab, fer])
        else:
            b = Box(Pnt(x0, y0, za), Pnt(x1, y1, zb))
            b.mat("air")
            solids.append(b)

    pcb_planes = [(z_pcb_top, "pcb_cu_top"), (z_pcb_bot, "pcb_cu_bot")]
    if three_pcb_planes:
        pcb_planes.append((z_pcb_mid, "pcb_cu_mid"))
    for z_p, name in pcb_planes:
        f = WorkPlane(Axes((0, 0, z_p), Z, X)).MoveTo(0.0423, 0.001).Rectangle(0.0437, 0.052).Face()
        f.name = name
        f.maxh = maxh_local
        faces_to_glue.append(f)

    f_coil = WorkPlane(Axes((0, 0, z_pcb_top), Z, X)).MoveTo(0.001, 0.001).Rectangle(0.041, 0.052).Face()
    f_coil.name = "coil_zone"
    f_coil.maxh = maxh_local
    faces_to_glue.append(f_coil)

    if z_metal is not None:
        fm = WorkPlane(Axes((0, 0, z_metal), Z, X)).MoveTo(-0.005, -0.008).Rectangle(0.100, 0.070).Face()
        fm.name = "ext_metal"
        fm.maxh = maxh_local
        faces_to_glue.append(fm)

    shape = Glue(solids + faces_to_glue)
    for f in shape.faces:
        if f.name is None:
            c = f.center
            if (c.x < x0 + 1e-3 or c.x > x1 - 1e-3 or
                c.y < y0 + 1e-3 or c.y > y1 - 1e-3 or
                c.z < z0 + 1e-3 or c.z > z1 - 1e-3):
                f.name = "outer"
    geo = OCCGeometry(shape)
    return Mesh(geo.GenerateMesh(maxh=maxh_global))

def build_As_hcurl(mesh, fes, mid, dl):
    vh1 = VectorH1(mesh, order=1)
    vpts = np.array([[v.point[0], v.point[1], v.point[2]] for v in mesh.vertices])
    As_vals = eval_As_points(vpts, mid, dl)
    gf_As_v = GridFunction(vh1)
    nv = mesh.nv
    gf_As_v.vec.FV().NumPy()[:nv] = As_vals[:, 0]
    gf_As_v.vec.FV().NumPy()[nv:2*nv] = As_vals[:, 1]
    gf_As_v.vec.FV().NumPy()[2*nv:3*nv] = As_vals[:, 2]
    gf_As = GridFunction(fes)
    gf_As.Set(gf_As_v)
    return gf_As

def solve_em(mesh, fes, gf_As, f_Hz, mid_src, dl_src, mid_other=None, dl_other=None,
             three_pcb_planes=False, metal_spec=None, ferrite_spec=None, eval_H_pt=None):
    w = 2.0 * math.pi * f_Hz
    Y_L1 = fill_factors["L1"] * sheet_admittance(f_Hz, SIGMA_CU, T_OUTER, 1.0, True)
    Y_L2 = fill_factors["L2"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, 1.0, True)
    Y_L3 = fill_factors["L3"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, 1.0, True)
    Y_L4 = fill_factors["L4"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, 1.0, True)
    Y_L5 = fill_factors["L5"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, 1.0, True)
    Y_L6 = fill_factors["L6"] * sheet_admittance(f_Hz, SIGMA_CU, T_OUTER, 1.0, True)

    if three_pcb_planes:
        Y_top, Y_mid, Y_bot = Y_L1 + Y_L2, Y_L3 + Y_L4, Y_L5 + Y_L6
    else:
        Y_top, Y_mid, Y_bot = Y_L1 + Y_L2 + Y_L3, 0.0, Y_L4 + Y_L5 + Y_L6

    Y_metal = 0.0
    if metal_spec is not None:
        Y_metal = sheet_admittance(f_Hz, metal_spec["sigma"], metal_spec["t"], metal_spec["mu_r"], False)

    u, v = fes.TnT()
    a = BilinearForm(fes, symmetric=True)
    a += NU0 * curl(u) * curl(v) * dx("air")
    a += 1e-6 * NU0 * u * v * dx("air")

    if ferrite_spec is not None:
        # Complex permeability mu_r = mu_real * (1 - j * tan_d) -> nu = NU0 / mu_r
        mu_c = ferrite_spec["mu_r"] * (1.0 - 1j * ferrite_spec["tan_d"])
        nu_fer = NU0 / mu_c
        a += nu_fer * curl(u) * curl(v) * dx("ferrite")
        a += 1e-6 * NU0 * u * v * dx("ferrite")

    a += 1j * w * Y_top * u.Trace() * v.Trace() * ds("pcb_cu_top")
    a += 1j * w * Y_bot * u.Trace() * v.Trace() * ds("pcb_cu_bot")
    if three_pcb_planes:
        a += 1j * w * Y_mid * u.Trace() * v.Trace() * ds("pcb_cu_mid")
    if metal_spec is not None:
        a += 1j * w * Y_metal * u.Trace() * v.Trace() * ds("ext_metal")

    f_form = LinearForm(fes)
    f_form += -1j * w * Y_top * gf_As.Trace() * v.Trace() * ds("pcb_cu_top")
    f_form += -1j * w * Y_bot * gf_As.Trace() * v.Trace() * ds("pcb_cu_bot")
    if three_pcb_planes:
        f_form += -1j * w * Y_mid * gf_As.Trace() * v.Trace() * ds("pcb_cu_mid")
    if metal_spec is not None:
        f_form += -1j * w * Y_metal * gf_As.Trace() * v.Trace() * ds("ext_metal")
    if ferrite_spec is not None:
        f_form += -(nu_fer - NU0) * curl(gf_As) * curl(v) * dx("ferrite")

    pre = Preconditioner(a, "bddc")
    a.Assemble()
    f_form.Assemble()
    gf_Ar = GridFunction(fes)
    gf_Ar.vec.data = GMRes(A=a.mat, b=f_form.vec, pre=pre.mat, tol=1e-9, maxsteps=600, printrates=False)

    flux_r = 0j
    for k in range(len(mid_src)):
        mip = mesh(mid_src[k, 0], mid_src[k, 1], mid_src[k, 2])
        flux_r += np.dot(np.array(gf_Ar(mip)), dl_src[k])
    dL_uH = flux_r.real * 1e6
    dR_rec = -w * flux_r.imag

    dM_uH = None
    if mid_other is not None:
        fo = 0j
        for k in range(len(mid_other)):
            mip = mesh(mid_other[k, 0], mid_other[k, 1], mid_other[k, 2])
            fo += np.dot(np.array(gf_Ar(mip)), dl_other[k])
        dM_uH = fo.real * 1e6

    nvec = specialcf.normal(3)
    Et = -1j * w * (gf_As + gf_Ar)
    Et_t = Et - (Et * nvec) * nvec
    E_sq = (Et_t * Conj(Et_t)).real
    P_top = 0.5 * Y_top.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("pcb_cu_top"))
    P_bot = 0.5 * Y_bot.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("pcb_cu_bot"))
    P_mid = 0.5 * Y_mid.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("pcb_cu_mid")) if three_pcb_planes else 0.0
    P_met = 0.5 * Y_metal.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("ext_metal")) if metal_spec is not None else 0.0

    # Ferrite core magnetic loss: P_fer = 0.5 * w * Im(-nu_fer) * int |B|^2 dV
    P_fer = 0.0
    if ferrite_spec is not None:
        Btot_cf = curl(gf_As) + curl(gf_Ar)
        B_sq = (Btot_cf * Conj(Btot_cf)).real
        P_fer = 0.5 * w * (-nu_fer.imag) * Integrate(B_sq, mesh, VOL, definedon=mesh.Materials("ferrite"))

    H_val = None
    if eval_H_pt is not None:
        Bs = eval_Bs_points(np.array([eval_H_pt]), mid_src, dl_src)[0]
        mip = mesh(float(eval_H_pt[0]), float(eval_H_pt[1]), float(eval_H_pt[2]))
        Br = np.array(curl(gf_Ar)(mip))
        H_val = float(np.linalg.norm(Bs + Br) / MU0)

    return {
        "dL_uH": round(dL_uH, 5),
        "dR_rec_ohm": round(dR_rec, 5),
        "dR_pcb_ohm": round(2.0*(P_top + P_mid + P_bot), 5),
        "dR_pcb_top_ohm": round(2.0*P_top, 5),
        "dR_pcb_mid_ohm": round(2.0*P_mid, 5),
        "dR_pcb_bot_ohm": round(2.0*P_bot, 5),
        "dR_metal_ohm": round(2.0*P_met, 5),
        "dR_ferrite_ohm": round(2.0*P_fer, 5),
        "dR_total_ohm": round(2.0*(P_top + P_mid + P_bot + P_met + P_fer), 5),
        "dM_other_uH": round(dM_uH, 5) if dM_uH is not None else None,
        "H_10mm_per_A": round(H_val, 3) if H_val is not None else None,
    }

def run_stage2():
    print("\n================ STAGE 2: ULTRA-FINE 3-PLANE (6-LAYER) CONVERGENCE & BROADBAND SWEEP ================", flush=True)
    out = {"convergence": [], "broadband_HF": [], "broadband_LF": []}
    with TaskManager():
        # 3-level mesh convergence on 3-plane 6-layer model
        for tag, mh_g, mh_l in [("coarse_4.0mm", 0.011, 0.0040), ("fine_2.5mm", 0.008, 0.0025), ("ultrafine_1.8mm", 0.0065, 0.0018)]:
            t0 = time.time()
            m = build_mesh(metal_z_mm=None, maxh_global=mh_g, maxh_local=mh_l, three_pcb_planes=True)
            fes = HCurl(m, order=2, complex=True, dirichlet="outer")
            as_hf = build_As_hcurl(m, fes, mid_hf, dl_hf)
            as_lf = build_As_hcurl(m, fes, mid_lf, dl_lf)
            r_hf = solve_em(m, fes, as_hf, 13.56e6, mid_hf, dl_hf, mid_lf, dl_lf, three_pcb_planes=True, eval_H_pt=[0.0238, 0.0406, 0.01077])
            r_lf = solve_em(m, fes, as_lf, 500e3, mid_lf, dl_lf, mid_hf, dl_hf, three_pcb_planes=True, eval_H_pt=[0.0229, 0.0143, 0.01077])
            el = time.time() - t0
            out["convergence"].append({"tag": tag, "ne": m.ne, "ndof": fes.ndof, "elapsed_s": round(el, 1), "HF_13.56MHz": r_hf, "LF_500kHz": r_lf})
            print(f"  [{tag}] ne={m.ne}, ndof={fes.ndof}, {el:.1f}s | HF dL={r_hf['dL_uH']:.4f}uH dR={r_hf['dR_pcb_ohm']:.4f}Ω (rec={r_hf['dR_rec_ohm']:.4f}) | LF500 dL={r_lf['dL_uH']:.3f}uH dR={r_lf['dR_pcb_ohm']:.4f}Ω", flush=True)

        # 15-point broadband sweep on fine_2.5mm mesh
        m_bb = build_mesh(metal_z_mm=None, maxh_global=0.0085, maxh_local=0.0028, three_pcb_planes=True)
        fes_bb = HCurl(m_bb, order=2, complex=True, dirichlet="outer")
        as_hf = build_As_hcurl(m_bb, fes_bb, mid_hf, dl_hf)
        as_lf = build_As_hcurl(m_bb, fes_bb, mid_lf, dl_lf)
        hf_freqs = [1e6, 2e6, 5e6, 8e6, 10e6, 12e6, 13.56e6, 15e6, 18e6, 20e6, 27.12e6]
        lf_freqs = [50e3, 80e3, 100e3, 125e3, 134.2e3, 160e3, 200e3, 250e3, 300e3, 375e3, 500e3, 750e3, 1e6, 2e6]
        for f in hf_freqs:
            r = solve_em(m_bb, fes_bb, as_hf, f, mid_hf, dl_hf, mid_lf, dl_lf, three_pcb_planes=True)
            L_e = L0_HF + r["dL_uH"]*1e-6
            Rac0 = rac_coil(Rdc_HF, f, 1)
            r.update({"f_MHz": f/1e6, "L_eff_uH": round(L_e*1e6, 4), "dL_pct": round(r["dL_uH"]/(L0_HF*1e6)*100, 3),
                      "R_coil_ohm": round(Rac0, 4), "Q_free": round(2*math.pi*f*L0_HF/Rac0, 2),
                      "Q_pcb": round(2*math.pi*f*L_e/(Rac0 + r["dR_pcb_ohm"]), 2)})
            out["broadband_HF"].append(r)
        for f in lf_freqs:
            r = solve_em(m_bb, fes_bb, as_lf, f, mid_lf, dl_lf, mid_hf, dl_hf, three_pcb_planes=True)
            L_e = L0_LF + r["dL_uH"]*1e-6
            Rac0 = rac_coil(Rdc_LF, f, 2)
            r.update({"f_kHz": f/1e3, "L_eff_uH": round(L_e*1e6, 3), "dL_pct": round(r["dL_uH"]/(L0_LF*1e6)*100, 3),
                      "R_coil_ohm": round(Rac0, 4), "Q_free": round(2*math.pi*f*L0_LF/Rac0, 2),
                      "Q_pcb": round(2*math.pi*f*L_e/(Rac0 + r["dR_pcb_ohm"]), 2)})
            out["broadband_LF"].append(r)

    with open(os.path.join(OUT_DIR, "stage2_pcb_ultrafine_broadband.json"), "w") as f:
        json.dump(out, f, indent=2)

    # Plot Stage 2 broadband Q & dL curves
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), dpi=160)
    f_h = [x["f_MHz"] for x in out["broadband_HF"]]
    axes[0].plot(f_h, [x["Q_free"] for x in out["broadband_HF"]], "b--o", lw=1.8, label="HF Free Space Q")
    axes[0].plot(f_h, [x["Q_pcb"] for x in out["broadband_HF"]], "r-s", lw=2.0, label="HF with 6-Layer PCB Cu")
    axes[0].axvline(13.56, color="green", ls=":", label="13.56 MHz")
    axes[0].set_title("HF_WIND Broadband Unloaded Q (1 - 27 MHz, 3D FEM)")
    axes[0].set_xlabel("Frequency (MHz)"); axes[0].set_ylabel("Unloaded Q"); axes[0].grid(True, alpha=0.3); axes[0].legend()

    f_l = [x["f_kHz"] for x in out["broadband_LF"]]
    axes[1].semilogx(f_l, [x["Q_free"] for x in out["broadband_LF"]], "b--o", lw=1.8, label="LF Free Space Q")
    axes[1].semilogx(f_l, [x["Q_pcb"] for x in out["broadband_LF"]], "r-s", lw=2.0, label="LF with 6-Layer PCB Cu")
    for ft in (125, 200, 300, 500):
        axes[1].axvline(ft, color="gray", ls=":", alpha=0.6)
    axes[1].set_title("LF_WIND Broadband Unloaded Q (50 kHz - 2 MHz, 3D FEM)")
    axes[1].set_xlabel("Frequency (kHz)"); axes[1].set_ylabel("Unloaded Q"); axes[1].grid(True, which="both", alpha=0.3); axes[1].legend()

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "stage2_broadband_Q_and_eddy.png"), dpi=160)
    plt.close(fig)
    print("Stage 2 DONE & SAVED!", flush=True)

def run_stage3(resume_3b_only=False):
    print("\n================ STAGE 3: 4-METAL x 7-DIST x 5-FREQ + FERRITE 2D OPTIMIZATION ================", flush=True)
    metals = {
        "Aluminum_1mm":    {"sigma": 3.5e7, "t": 1.0e-3, "mu_r": 1.0},
        "Copper_0.5mm":    {"sigma": 5.8e7, "t": 0.5e-3, "mu_r": 1.0},
        "SS304_0.5mm":     {"sigma": 1.4e6, "t": 0.5e-3, "mu_r": 1.0},
        "Steel_Ferro_1mm": {"sigma": 7.0e6, "t": 1.0e-3, "mu_r": 100.0},
    }
    distances = [1.0, 2.0, 3.0, 5.0, 8.0, 12.0, 20.0]
    ckpt_path = os.path.join(OUT_DIR, "stage3_metal_and_ferrite_matrix.json")
    if resume_3b_only and os.path.exists(ckpt_path):
        with open(ckpt_path) as f:
            out = json.load(f)
        out.setdefault("ferrite_2d_opt", {})
        print(f"Resumed Stage 3A checkpoint ({len(out.get('metal_matrix', {}))} distances already done)!", flush=True)
    else:
        out = {"metal_matrix": {}, "ferrite_2d_opt": {}}

    with TaskManager():
        if not resume_3b_only:
            for z_mm in distances:
                t0 = time.time()
                m = build_mesh(metal_z_mm=z_mm, maxh_global=0.011, maxh_local=0.0042, three_pcb_planes=False)
                fes = HCurl(m, order=2, complex=True, dirichlet="outer")
                as_hf = build_As_hcurl(m, fes, mid_hf, dl_hf)
                as_lf = build_As_hcurl(m, fes, mid_lf, dl_lf)
                z_key = f"z_{z_mm:g}mm"
                out["metal_matrix"][z_key] = {}
                for mname, mspec in metals.items():
                    entry = {}
                    r_hf = solve_em(m, fes, as_hf, 13.56e6, mid_hf, dl_hf, metal_spec=mspec, eval_H_pt=[0.0238, 0.0406, 0.01077])
                    L_e = L0_HF + r_hf["dL_uH"]*1e-6
                    r_hf["dL_pct"] = round(r_hf["dL_uH"]/(L0_HF*1e6)*100, 2)
                    r_hf["f0_MHz"] = round(1.0/(2*math.pi*math.sqrt(max(L_e,1e-9)*136e-12))/1e6, 3)
                    entry["HF_13.56MHz"] = r_hf
                    for fk in (125, 200, 300, 500):
                        r_lf = solve_em(m, fes, as_lf, fk*1e3, mid_lf, dl_lf, metal_spec=mspec, eval_H_pt=[0.0229, 0.0143, 0.01077])
                        r_lf["dL_pct"] = round(r_lf["dL_uH"]/(L0_LF*1e6)*100, 2)
                        entry[f"LF_{fk}kHz"] = r_lf
                    out["metal_matrix"][z_key][mname] = entry
                print(f"  z={z_mm:4.1f}mm ({time.time()-t0:.1f}s) done for all 4 metals x 5 freqs | Al HF dL={out['metal_matrix'][z_key]['Aluminum_1mm']['HF_13.56MHz']['dL_pct']:+.1f}%, SS304 HF dL={out['metal_matrix'][z_key]['SS304_0.5mm']['HF_13.56MHz']['dL_pct']:+.1f}%, Steel LF125 dL={out['metal_matrix'][z_key]['Steel_Ferro_1mm']['LF_125kHz']['dL_pct']:+.1f}%", flush=True)
                with open(ckpt_path, "w") as f:
                    json.dump(out, f, indent=2)

        # Ferrite 2D parameter optimization: thickness x mu_r (with realistic tan_d = 0.02) at z = 2 mm & 5 mm above Al plate
        print("\n--- Stage 3B: Ferrite Anti-Metal Sheet 2D Optimization ---", flush=True)
        for z_mm in (2.0, 5.0):
            out["ferrite_2d_opt"][f"z_{int(z_mm)}mm"] = {}
            for t_fer in (0.1, 0.2, 0.3, 0.5):
                t0 = time.time()
                m_f = build_mesh(metal_z_mm=z_mm, ferrite_t_mm=t_fer, maxh_global=0.011, maxh_local=0.0042, three_pcb_planes=False)
                fes_f = HCurl(m_f, order=2, complex=True, dirichlet="outer")
                as_hf = build_As_hcurl(m_f, fes_f, mid_hf, dl_hf)
                as_lf = build_As_hcurl(m_f, fes_f, mid_lf, dl_lf)
                t_key = f"t_{t_fer}mm"
                out["ferrite_2d_opt"][f"z_{int(z_mm)}mm"][t_key] = {}
                for mu_r in (60.0, 120.0, 200.0):
                    fspec = {"mu_r": mu_r, "tan_d": 0.02}
                    mspec = metals["Aluminum_1mm"]
                    r_hf = solve_em(m_f, fes_f, as_hf, 13.56e6, mid_hf, dl_hf, metal_spec=mspec, ferrite_spec=fspec, eval_H_pt=[0.0238, 0.0406, 0.01077])
                    L_e = L0_HF + r_hf["dL_uH"]*1e-6
                    r_hf["dL_pct"] = round(r_hf["dL_uH"]/(L0_HF*1e6)*100, 2)
                    r_hf["f0_MHz"] = round(1.0/(2*math.pi*math.sqrt(max(L_e,1e-9)*136e-12))/1e6, 3)
                    r_lf125 = solve_em(m_f, fes_f, as_lf, 125e3, mid_lf, dl_lf, metal_spec=mspec, ferrite_spec=fspec, eval_H_pt=[0.0229, 0.0143, 0.01077])
                    r_lf125["dL_pct"] = round(r_lf125["dL_uH"]/(L0_LF*1e6)*100, 2)
                    r_lf500 = solve_em(m_f, fes_f, as_lf, 500e3, mid_lf, dl_lf, metal_spec=mspec, ferrite_spec=fspec, eval_H_pt=[0.0229, 0.0143, 0.01077])
                    r_lf500["dL_pct"] = round(r_lf500["dL_uH"]/(L0_LF*1e6)*100, 2)
                    out["ferrite_2d_opt"][f"z_{int(z_mm)}mm"][t_key][f"mu_{int(mu_r)}"] = {
                        "HF_13.56MHz": r_hf, "LF_125kHz": r_lf125, "LF_500kHz": r_lf500
                    }
                print(f"  Ferrite z={z_mm}mm t={t_fer}mm ({time.time()-t0:.1f}s) | mu=120: HF dL={out['ferrite_2d_opt'][f'z_{int(z_mm)}mm'][t_key]['mu_120']['HF_13.56MHz']['dL_pct']:+.2f}% f0={out['ferrite_2d_opt'][f'z_{int(z_mm)}mm'][t_key]['mu_120']['HF_13.56MHz']['f0_MHz']:.2f}MHz, LF125 dL={out['ferrite_2d_opt'][f'z_{int(z_mm)}mm'][t_key]['mu_120']['LF_125kHz']['dL_pct']:+.2f}%", flush=True)
                with open(os.path.join(OUT_DIR, "stage3_metal_and_ferrite_matrix.json"), "w") as f:
                    json.dump(out, f, indent=2)

    # Plot Stage 3 summary
    fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.8), dpi=160)
    for mname, sty in [("Aluminum_1mm","o-"), ("Copper_0.5mm","s--"), ("SS304_0.5mm","^-"), ("Steel_Ferro_1mm","d-.")]:
        axes[0].plot(distances, [out["metal_matrix"][f"z_{z:g}mm"][mname]["HF_13.56MHz"]["dL_pct"] for z in distances], sty, lw=2, label=mname)
        axes[1].plot(distances, [out["metal_matrix"][f"z_{z:g}mm"][mname]["LF_125kHz"]["dL_pct"] for z in distances], sty, lw=2, label=mname)
    axes[0].set_title("HF 13.56 MHz: Inductance Shift vs 4 Metal Materials"); axes[0].set_xlabel("z (mm)"); axes[0].set_ylabel("dL / L0 (%)"); axes[0].grid(True, alpha=0.3); axes[0].legend(fontsize=8)
    axes[1].set_title("LF 125 kHz: Inductance Shift vs 4 Metal Materials"); axes[1].set_xlabel("z (mm)"); axes[1].set_ylabel("dL / L0 (%)"); axes[1].grid(True, alpha=0.3); axes[1].legend(fontsize=8)

    # Ferrite heatmap at z=2mm for HF f0
    ts = [0.1, 0.2, 0.3, 0.5]
    mus = [60, 120, 200]
    mat_f0 = np.array([[out["ferrite_2d_opt"]["z_2mm"][f"t_{t}mm"][f"mu_{mu}"]["HF_13.56MHz"]["f0_MHz"] for mu in mus] for t in ts])
    im = axes[2].imshow(mat_f0, cmap="RdYlGn_r", aspect="auto", vmin=11.0, vmax=16.5)
    axes[2].set_xticks(range(len(mus))); axes[2].set_xticklabels([f"mu={m}" for m in mus])
    axes[2].set_yticks(range(len(ts))); axes[2].set_yticklabels([f"t={t}mm" for t in ts])
    for i in range(len(ts)):
        for j in range(len(mus)):
            axes[2].text(j, i, f"{mat_f0[i,j]:.2f}\nMHz", ha="center", va="center", color="black", fontsize=9, fontweight="bold")
    axes[2].set_title("HF f0 (MHz) with Ferrite at z=2mm Al\n(Target = 13.56 MHz)")
    plt.colorbar(im, ax=axes[2], label="f0 (MHz)")
    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "stage3_4metals_and_ferrite_opt.png"), dpi=160)
    plt.close(fig)
    print("Stage 3 DONE & SAVED!", flush=True)

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("all", "stage2"):
        run_stage2()
    if mode in ("all", "stage3"):
        run_stage3(resume_3b_only=False)
    if mode == "stage3b":
        run_stage3(resume_3b_only=True)
