import json, math, time, os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm
from netgen.occ import Box, Pnt, Glue, OCCGeometry, X, Y, Z, Axes, WorkPlane
from ngsolve import *
from ngsolve.krylovspace import GMRes

SetNumThreads(22)
MU0 = 4e-7 * math.pi
NU0 = 1.0 / MU0
SIGMA_CU = 5.8e7
SIGMA_AL = 3.5e7
T_OUTER = 35e-6
T_INNER = 15.2e-6
T_AL = 1.0e-3

OUT_DIR = "/var/tmp/r9g-em-coil/results"
os.makedirs(OUT_DIR, exist_ok=True)

with open("/var/tmp/r9g-em-coil/v11_coil_and_copper_geom.json") as f:
    G = json.load(f)

def subdivide_coil(edges, max_len=0.0012):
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

# Free-space baseline values (verified in local 3D Neumann extraction)
L0_HF = 1.0707e-6   # H
Rdc_HF = 0.622      # Ohm
L0_LF = 93.2834e-6  # H
Rdc_LF = 17.226     # Ohm
M0_HL = -0.6807e-6  # H

def rac_coil(R_dc, f_Hz, n_layers=1):
    delta = math.sqrt(1.0 / (math.pi * f_Hz * MU0 * SIGMA_CU))
    xi = T_OUTER / (2.0 * delta)
    F_skin = 1.0 + (4.0/45.0)*(xi**4) if xi < 0.05 else xi*(math.sinh(2*xi)+math.sin(2*xi))/(math.cosh(2*xi)-math.cos(2*xi))
    F_prox = 1.0 + (0.35 if n_layers == 1 else 0.65)*(xi**2)/(1.0 + 0.5*xi)
    return R_dc * F_skin * F_prox

def sheet_admittance(f_Hz, sigma, thickness, two_sided=True):
    w = 2.0 * math.pi * f_Hz
    delta = math.sqrt(2.0 / (w * MU0 * sigma))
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

RECT_AREA = 43.7 * 52.0
fill_factors = {}
for k, polys in G["copper_regions"].items():
    tot_a = sum(p["area"] for p in polys)
    fill_factors[k] = min(1.0, tot_a / RECT_AREA)
print("6-layer PCB copper fill factors (right half X=42.3..86.0mm):", {k: round(v, 3) for k, v in fill_factors.items()}, flush=True)

def build_mesh(metal_z_mm=None, ferrite_below_metal=False, maxh_global=0.011, maxh_local=0.0045):
    x0, x1 = -0.045, 0.135
    y0, y1 = -0.040, 0.095
    z0, z1 = -0.055, 0.055

    z_pcb_bot = -0.00070
    z_pcb_top = +0.00070

    z_cuts = [z0, z_pcb_bot, z_pcb_top, z1]
    z_metal = None
    z_fer_lo = None
    z_fer_hi = None
    if metal_z_mm is not None:
        z_metal = -(0.00077 + metal_z_mm * 1e-3)
        z_cuts.append(z_metal)
        if ferrite_below_metal:
            z_fer_lo = z_metal + 0.00015
            z_fer_hi = z_fer_lo + 0.00030
            if z_fer_hi >= z_pcb_bot - 0.0002:
                z_fer_lo = z_metal + 0.00010
                z_fer_hi = z_fer_lo + 0.00025
            z_cuts.extend([z_fer_lo, z_fer_hi])

    z_cuts = sorted(set(round(z, 7) for z in z_cuts))
    solids = []
    faces_to_glue = []

    for i in range(len(z_cuts) - 1):
        za, zb = z_cuts[i], z_cuts[i+1]
        if ferrite_below_metal and z_fer_lo is not None and abs(za - z_fer_lo) < 1e-6 and abs(zb - z_fer_hi) < 1e-6:
            fer = Box(Pnt(0.000, 0.000, za), Pnt(0.047, 0.055, zb))
            fer.mat("ferrite")
            fer.maxh = 0.004
            air_slab = Box(Pnt(x0, y0, za), Pnt(x1, y1, zb)) - fer
            air_slab.mat("air")
            solids.extend([air_slab, fer])
        else:
            b = Box(Pnt(x0, y0, za), Pnt(x1, y1, zb))
            b.mat("air")
            solids.append(b)

    for z_p, name in ((z_pcb_top, "pcb_cu_top"), (z_pcb_bot, "pcb_cu_bot")):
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
    mesh = Mesh(geo.GenerateMesh(maxh=maxh_global))
    return mesh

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

def solve_case(mesh, fes, gf_As, f_Hz, mid_src, dl_src, mid_other, dl_other,
               has_metal=False, has_ferrite=False, mu_r_ferrite=120.0):
    w = 2.0 * math.pi * f_Hz
    Y_L1 = fill_factors["L1"] * sheet_admittance(f_Hz, SIGMA_CU, T_OUTER, two_sided=True)
    Y_L2 = fill_factors["L2"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, two_sided=True)
    Y_L3 = fill_factors["L3"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, two_sided=True)
    Y_L4 = fill_factors["L4"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, two_sided=True)
    Y_L5 = fill_factors["L5"] * sheet_admittance(f_Hz, SIGMA_CU, T_INNER, two_sided=True)
    Y_L6 = fill_factors["L6"] * sheet_admittance(f_Hz, SIGMA_CU, T_OUTER, two_sided=True)
    Y_pcb_top = Y_L1 + Y_L2 + Y_L3
    Y_pcb_bot = Y_L4 + Y_L5 + Y_L6
    Y_metal = sheet_admittance(f_Hz, SIGMA_AL, T_AL, two_sided=False) if has_metal else 0.0

    u, v = fes.TnT()
    nu_fer = NU0 / mu_r_ferrite
    a = BilinearForm(fes, symmetric=True)
    a += NU0 * curl(u) * curl(v) * dx("air")
    if has_ferrite:
        a += nu_fer * curl(u) * curl(v) * dx("ferrite")
        a += 1e-6 * nu_fer * u * v * dx("ferrite")
    a += 1e-6 * NU0 * u * v * dx("air")
    a += 1j * w * Y_pcb_top * u.Trace() * v.Trace() * ds("pcb_cu_top")
    a += 1j * w * Y_pcb_bot * u.Trace() * v.Trace() * ds("pcb_cu_bot")
    if has_metal:
        a += 1j * w * Y_metal * u.Trace() * v.Trace() * ds("ext_metal")

    f_form = LinearForm(fes)
    f_form += -1j * w * Y_pcb_top * gf_As.Trace() * v.Trace() * ds("pcb_cu_top")
    f_form += -1j * w * Y_pcb_bot * gf_As.Trace() * v.Trace() * ds("pcb_cu_bot")
    if has_metal:
        f_form += -1j * w * Y_metal * gf_As.Trace() * v.Trace() * ds("ext_metal")
    if has_ferrite:
        f_form += -(nu_fer - NU0) * curl(gf_As) * curl(v) * dx("ferrite")

    pre = Preconditioner(a, "bddc")
    a.Assemble()
    f_form.Assemble()
    gf_Ar = GridFunction(fes)
    gf_Ar.vec.data = GMRes(A=a.mat, b=f_form.vec, pre=pre.mat, tol=1e-9, maxsteps=500, printrates=False)

    flux_r = 0j
    for k in range(len(mid_src)):
        mip = mesh(mid_src[k, 0], mid_src[k, 1], mid_src[k, 2])
        flux_r += np.dot(np.array(gf_Ar(mip)), dl_src[k])
    dL_H = flux_r.real
    dR_rec = -w * flux_r.imag

    flux_other = 0j
    for k in range(len(mid_other)):
        mip = mesh(mid_other[k, 0], mid_other[k, 1], mid_other[k, 2])
        flux_other += np.dot(np.array(gf_Ar(mip)), dl_other[k])
    dM_H = flux_other.real

    nvec = specialcf.normal(3)
    Et = -1j * w * (gf_As + gf_Ar)
    Et_t = Et - (Et * nvec) * nvec
    E_sq = (Et_t * Conj(Et_t)).real
    P_pcb_top = 0.5 * Y_pcb_top.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("pcb_cu_top"))
    P_pcb_bot = 0.5 * Y_pcb_bot.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("pcb_cu_bot"))
    P_metal = 0.5 * Y_metal.real * Integrate(E_sq, mesh, BND, definedon=mesh.Boundaries("ext_metal")) if has_metal else 0.0
    dR_joule_pcb = 2.0 * (P_pcb_top + P_pcb_bot)
    dR_joule_metal = 2.0 * P_metal
    dR_joule_tot = dR_joule_pcb + dR_joule_metal

    return gf_Ar, {
        "dL_uH": dL_H * 1e6,
        "dR_rec_ohm": dR_rec,
        "dR_joule_tot_ohm": dR_joule_tot,
        "dR_joule_pcb_ohm": dR_joule_pcb,
        "dR_joule_metal_ohm": dR_joule_metal,
        "dM_other_uH": dM_H * 1e6,
    }

def eval_total_H(mesh, gf_Ar, pts, mid_src, dl_src, I_rms=1.0):
    Bs = eval_Bs_points(pts, mid_src, dl_src)
    curl_Ar = curl(gf_Ar)
    Br = np.zeros((len(pts), 3), dtype=np.complex128)
    for i, p in enumerate(pts):
        try:
            mip = mesh(float(p[0]), float(p[1]), float(p[2]))
            Br[i] = np.array(curl_Ar(mip))
        except Exception:
            pass
    Btot = Bs + Br
    Hmag = np.sqrt(np.sum(np.abs(Btot)**2, axis=1)) / MU0 * I_rms
    return Hmag, Btot / MU0 * I_rms

def eval_eddy_K(mesh, gf_As, gf_Ar, f_Hz, pts_xy, z_sheet, Y_sheet, I_rms=1.0):
    w = 2.0 * math.pi * f_Hz
    Kmag = np.zeros(len(pts_xy))
    for i, (x, y) in enumerate(pts_xy):
        try:
            mip = mesh(float(x), float(y), float(z_sheet))
            Atot = np.array(gf_As(mip)) + np.array(gf_Ar(mip))
            Et_xy = -1j * w * Atot[:2]
            K_xy = Y_sheet * Et_xy * I_rms
            Kmag[i] = float(np.sqrt(np.sum(np.abs(K_xy)**2)))
        except Exception:
            pass
    return Kmag

all_results = {"fill_factors": fill_factors, "pcb_only": {}, "mesh_convergence": {}, "metal_sweep": {}, "ferrite_rescue": {}}

with TaskManager():
    print("\n=== PART 1: PCB 6-LAYER ADJACENT COPPER ONLY ===", flush=True)
    t0 = time.time()
    mesh_pcb = build_mesh(metal_z_mm=None, maxh_global=0.011, maxh_local=0.0040)
    fes_pcb = HCurl(mesh_pcb, order=2, complex=True, dirichlet="outer")
    print(f"PCB-only mesh: ne={mesh_pcb.ne}, ndof={fes_pcb.ndof} ({time.time()-t0:.1f}s)", flush=True)

    gf_As_hf_pcb = build_As_hcurl(mesh_pcb, fes_pcb, mid_hf, dl_hf)
    gf_As_lf_pcb = build_As_hcurl(mesh_pcb, fes_pcb, mid_lf, dl_lf)

    gf_Ar_hf_pcb, res_hf_pcb = solve_case(mesh_pcb, fes_pcb, gf_As_hf_pcb, 13.56e6, mid_hf, dl_hf, mid_lf, dl_lf)
    L_hf_eff = L0_HF + res_hf_pcb["dL_uH"]*1e-6
    Rac_hf_0 = rac_coil(Rdc_HF, 13.56e6, n_layers=1)
    Rac_hf_eff = Rac_hf_0 + res_hf_pcb["dR_joule_tot_ohm"]
    res_hf_pcb.update({
        "L0_uH": L0_HF*1e6, "L_eff_uH": L_hf_eff*1e6, "dL_pct": res_hf_pcb["dL_uH"]/(L0_HF*1e6)*100,
        "R_coil_ohm": Rac_hf_0, "R_eff_ohm": Rac_hf_eff,
        "Q_free": (2*math.pi*13.56e6*L0_HF)/Rac_hf_0,
        "Q_with_pcb": (2*math.pi*13.56e6*L_hf_eff)/Rac_hf_eff,
        "f0_free_MHz": 1.0/(2*math.pi*math.sqrt(L0_HF*136e-12))/1e6,
        "f0_pcb_MHz": 1.0/(2*math.pi*math.sqrt(L_hf_eff*136e-12))/1e6,
    })
    all_results["pcb_only"]["HF_13.56MHz"] = res_hf_pcb
    print(f"  HF 13.56MHz (PCB Cu): L={res_hf_pcb['L_eff_uH']:.4f}uH (dL={res_hf_pcb['dL_pct']:+.2f}%), dR_pcb={res_hf_pcb['dR_joule_pcb_ohm']:.4f} Ohm (rec={res_hf_pcb['dR_rec_ohm']:.4f}), Q: {res_hf_pcb['Q_free']:.1f}->{res_hf_pcb['Q_with_pcb']:.1f}, f0: {res_hf_pcb['f0_free_MHz']:.2f}->{res_hf_pcb['f0_pcb_MHz']:.2f} MHz, dM_LF={res_hf_pcb['dM_other_uH']:+.4f}uH", flush=True)

    gf_Ar_lf_125 = None
    gf_Ar_lf_500 = None
    for fk in (125.0, 134.2, 200.0, 250.0, 300.0, 375.0, 500.0):
        gf_Ar_lf, res_lf = solve_case(mesh_pcb, fes_pcb, gf_As_lf_pcb, fk*1e3, mid_lf, dl_lf, mid_hf, dl_hf)
        L_eff = L0_LF + res_lf["dL_uH"]*1e-6
        Rac0 = rac_coil(Rdc_LF, fk*1e3, n_layers=2)
        Race = Rac0 + res_lf["dR_joule_tot_ohm"]
        res_lf.update({
            "L0_uH": L0_LF*1e6, "L_eff_uH": L_eff*1e6, "dL_pct": res_lf["dL_uH"]/(L0_LF*1e6)*100,
            "R_coil_ohm": Rac0, "R_eff_ohm": Race,
            "Q_free": (2*math.pi*fk*1e3*L0_LF)/Rac0, "Q_with_pcb": (2*math.pi*fk*1e3*L_eff)/Race,
        })
        all_results["pcb_only"][f"LF_{fk:g}kHz"] = res_lf
        if fk == 125.0: gf_Ar_lf_125 = gf_Ar_lf
        if fk == 500.0: gf_Ar_lf_500 = gf_Ar_lf
        print(f"  LF {fk:5g}kHz (PCB Cu): L={res_lf['L_eff_uH']:.2f}uH (dL={res_lf['dL_pct']:+.2f}%), dR_pcb={res_lf['dR_joule_pcb_ohm']:.4f} Ohm (rec={res_lf['dR_rec_ohm']:.4f}), Q: {res_lf['Q_free']:.2f}->{res_lf['Q_with_pcb']:.2f}", flush=True)

    print("\nRendering 3D Field & Eddy-Current Maps (HF & LF)...", flush=True)
    I_hf_rms = 0.0732 / math.sqrt(2)
    nx, ny = 88, 58
    xs = np.linspace(0.0, 0.088, nx)
    ys = np.linspace(0.0, 0.056, ny)
    XX, YY = np.meshgrid(xs, ys)
    pts_xy5 = np.column_stack([XX.ravel(), YY.ravel(), np.full(nx*ny, 0.00577)])
    H_hf_xy, _ = eval_total_H(mesh_pcb, gf_Ar_hf_pcb, pts_xy5, mid_hf, dl_hf, I_hf_rms)
    H_hf_xy = H_hf_xy.reshape(ny, nx)

    nxz, nzz = 88, 58
    xs_xz = np.linspace(-0.005, 0.088, nxz)
    zs_xz = np.linspace(-0.025, 0.030, nzz)
    XXz, ZZz = np.meshgrid(xs_xz, zs_xz)
    pts_xz_hf = np.column_stack([XXz.ravel(), np.full(nxz*nzz, 0.0406), ZZz.ravel()])
    H_hf_xz, _ = eval_total_H(mesh_pcb, gf_Ar_hf_pcb, pts_xz_hf, mid_hf, dl_hf, I_hf_rms)
    H_hf_xz = H_hf_xz.reshape(nzz, nxz)

    nxe, nye = 48, 52
    xe = np.linspace(0.0425, 0.0855, nxe)
    ye = np.linspace(0.0015, 0.0525, nye)
    XXe, YYe = np.meshgrid(xe, ye)
    pts_eddy = np.column_stack([XXe.ravel(), YYe.ravel()])
    Y_top_hf = (fill_factors["L1"]*sheet_admittance(13.56e6, SIGMA_CU, T_OUTER, True) +
                fill_factors["L2"]*sheet_admittance(13.56e6, SIGMA_CU, T_INNER, True) +
                fill_factors["L3"]*sheet_admittance(13.56e6, SIGMA_CU, T_INNER, True))
    K_hf_eddy = eval_eddy_K(mesh_pcb, gf_As_hf_pcb, gf_Ar_hf_pcb, 13.56e6, pts_eddy, 0.00070, Y_top_hf, I_hf_rms).reshape(nye, nxe)

    fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.8), dpi=160)
    im0 = axes[0].pcolormesh(XX*1e3, YY*1e3, np.maximum(H_hf_xy, 0.02), norm=LogNorm(vmin=0.05, vmax=8.0), cmap="inferno", shading="auto")
    axes[0].contour(XX*1e3, YY*1e3, H_hf_xy, levels=[1.5, 3.0, 5.0], colors=["cyan", "lime", "white"], linewidths=1.2)
    axes[0].plot([2.5, 45.2, 45.2, 2.5, 2.5], [28.8, 28.8, 52.4, 52.4, 28.8], "w--", lw=1.2, label="HF_WIND")
    axes[0].plot([42.3, 86.0, 86.0, 42.3, 42.3], [1.0, 1.0, 53.0, 53.0, 1.0], color="#66ccff", ls=":", lw=1.2, label="PCB Cu Planes")
    axes[0].set_title("HF 13.56 MHz: |H| (A/m RMS) at z = +5 mm\n(Cyan = ISO 14443 1.5 A/m)")
    axes[0].set_xlabel("X (mm)"); axes[0].set_ylabel("Y (mm)"); axes[0].set_aspect("equal"); axes[0].legend(loc="lower right", fontsize=8)
    plt.colorbar(im0, ax=axes[0], label="|H| (A/m RMS)")

    im1 = axes[1].pcolormesh(XXz*1e3, ZZz*1e3, np.maximum(H_hf_xz, 0.02), norm=LogNorm(vmin=0.05, vmax=10.0), cmap="inferno", shading="auto")
    axes[1].contour(XXz*1e3, ZZz*1e3, H_hf_xz, levels=[1.5, 3.0], colors=["cyan", "lime"], linewidths=1.2)
    axes[1].plot([2.5, 45.2], [0.77, 0.77], "w-", lw=2.5, label="HF_WIND")
    axes[1].fill_between([42.3, 86.0], -0.77, 0.77, color="#66ccff", alpha=0.45, label="6-Layer PCB Cu")
    axes[1].set_title("HF 13.56 MHz: XZ Cross-Section (Y = 40.6 mm)\n(3D H-Field & PCB Cu Eddy Shielding)")
    axes[1].set_xlabel("X (mm)"); axes[1].set_ylabel("Z (mm)"); axes[1].legend(loc="upper right", fontsize=8)
    plt.colorbar(im1, ax=axes[1], label="|H| (A/m RMS)")

    im2 = axes[2].pcolormesh(XXe*1e3, YYe*1e3, np.maximum(K_hf_eddy, 1e-4), norm=LogNorm(vmin=1e-3, vmax=max(0.5, float(K_hf_eddy.max()))), cmap="viridis", shading="auto")
    axes[2].set_title(f"HF 13.56 MHz: Induced Eddy Current |Ks| on PCB Cu\n(dL={res_hf_pcb['dL_pct']:+.2f}%, dR_eddy={res_hf_pcb['dR_joule_pcb_ohm']:.3f} Ohm)")
    axes[2].set_xlabel("X (mm)"); axes[2].set_ylabel("Y (mm)"); axes[2].set_aspect("equal")
    plt.colorbar(im2, ax=axes[2], label="|Ks| (A/m RMS)")

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "3D_HF_13p56MHz_field_and_eddy.png"), dpi=160)
    plt.close(fig)

    I_lf125_rms = 0.0493 / math.sqrt(2)
    I_lf500_rms = 0.0203 / math.sqrt(2)
    pts_xy10 = np.column_stack([XX.ravel(), YY.ravel(), np.full(nx*ny, 0.01077)])
    H_lf125_xy, _ = eval_total_H(mesh_pcb, gf_Ar_lf_125, pts_xy10, mid_lf, dl_lf, I_lf125_rms)
    H_lf125_xy = H_lf125_xy.reshape(ny, nx)
    H_lf500_xy, _ = eval_total_H(mesh_pcb, gf_Ar_lf_500, pts_xy10, mid_lf, dl_lf, I_lf500_rms)
    H_lf500_xy = H_lf500_xy.reshape(ny, nx)

    pts_xz_lf = np.column_stack([XXz.ravel(), np.full(nxz*nzz, 0.0143), ZZz.ravel()])
    H_lf125_xz, _ = eval_total_H(mesh_pcb, gf_Ar_lf_125, pts_xz_lf, mid_lf, dl_lf, I_lf125_rms)
    H_lf125_xz = H_lf125_xz.reshape(nzz, nxz)

    fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.8), dpi=160)
    im0 = axes[0].pcolormesh(XX*1e3, YY*1e3, np.maximum(H_lf125_xy, 0.05), norm=LogNorm(vmin=0.2, vmax=40.0), cmap="plasma", shading="auto")
    axes[0].contour(XX*1e3, YY*1e3, H_lf125_xy, levels=[5.0, 15.0, 25.0], colors=["cyan", "lime", "white"], linewidths=1.2)
    axes[0].plot([2.5, 43.4, 43.4, 2.5, 2.5], [2.15, 2.15, 26.45, 26.45, 2.15], "w--", lw=1.2, label="LF_WIND")
    axes[0].plot([42.3, 86.0, 86.0, 42.3, 42.3], [1.0, 1.0, 53.0, 53.0, 1.0], color="#66ccff", ls=":", lw=1.2, label="PCB Cu")
    axes[0].set_title(f"LF 125 kHz: |H| at z = +10 mm\n(dL_pcb={all_results['pcb_only']['LF_125kHz']['dL_pct']:+.2f}%, max={H_lf125_xy.max():.1f} A/m)")
    axes[0].set_xlabel("X (mm)"); axes[0].set_ylabel("Y (mm)"); axes[0].set_aspect("equal"); axes[0].legend(loc="upper right", fontsize=8)
    plt.colorbar(im0, ax=axes[0], label="|H| (A/m RMS)")

    im1 = axes[1].pcolormesh(XX*1e3, YY*1e3, np.maximum(H_lf500_xy, 0.05), norm=LogNorm(vmin=0.2, vmax=20.0), cmap="plasma", shading="auto")
    axes[1].contour(XX*1e3, YY*1e3, H_lf500_xy, levels=[3.0, 8.0, 12.0], colors=["cyan", "lime", "white"], linewidths=1.2)
    axes[1].plot([2.5, 43.4, 43.4, 2.5, 2.5], [2.15, 2.15, 26.45, 26.45, 2.15], "w--", lw=1.2, label="LF_WIND")
    axes[1].plot([42.3, 86.0, 86.0, 42.3, 42.3], [1.0, 1.0, 53.0, 53.0, 1.0], color="#66ccff", ls=":", lw=1.2, label="PCB Cu")
    axes[1].set_title(f"LF 500 kHz: |H| at z = +10 mm\n(dL_pcb={all_results['pcb_only']['LF_500kHz']['dL_pct']:+.2f}%, max={H_lf500_xy.max():.1f} A/m)")
    axes[1].set_xlabel("X (mm)"); axes[1].set_ylabel("Y (mm)"); axes[1].set_aspect("equal"); axes[1].legend(loc="upper right", fontsize=8)
    plt.colorbar(im1, ax=axes[1], label="|H| (A/m RMS)")

    im2 = axes[2].pcolormesh(XXz*1e3, ZZz*1e3, np.maximum(H_lf125_xz, 0.05), norm=LogNorm(vmin=0.2, vmax=60.0), cmap="plasma", shading="auto")
    axes[2].contour(XXz*1e3, ZZz*1e3, H_lf125_xz, levels=[5.0, 20.0], colors=["cyan", "lime"], linewidths=1.2)
    axes[2].plot([2.5, 43.4], [0.77, 0.77], "w-", lw=2.5, label="LF_WIND (Top+Bot)")
    axes[2].plot([2.5, 43.4], [-0.77, -0.77], "w-", lw=2.5)
    axes[2].fill_between([42.3, 86.0], -0.77, 0.77, color="#66ccff", alpha=0.45, label="6-Layer PCB Cu")
    axes[2].set_title("LF 125 kHz: XZ Cross-Section (Y = 14.3 mm)\n(3D H-Field Distribution)")
    axes[2].set_xlabel("X (mm)"); axes[2].set_ylabel("Z (mm)"); axes[2].legend(loc="upper right", fontsize=8)
    plt.colorbar(im2, ax=axes[2], label="|H| (A/m RMS)")

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "3D_LF_125_500kHz_field_and_eddy.png"), dpi=160)
    plt.close(fig)

    print("\n=== PART 2: MESH CONVERGENCE CHECK (FINE MESH) ===", flush=True)
    mesh_fine = build_mesh(metal_z_mm=None, maxh_global=0.008, maxh_local=0.0028)
    fes_fine = HCurl(mesh_fine, order=2, complex=True, dirichlet="outer")
    print(f"Fine mesh: ne={mesh_fine.ne}, ndof={fes_fine.ndof}", flush=True)
    gf_As_hf_f = build_As_hcurl(mesh_fine, fes_fine, mid_hf, dl_hf)
    _, res_hf_fine = solve_case(mesh_fine, fes_fine, gf_As_hf_f, 13.56e6, mid_hf, dl_hf, mid_lf, dl_lf)
    all_results["mesh_convergence"]["HF_13.56MHz_fine"] = {
        "ne": mesh_fine.ne, "ndof": fes_fine.ndof,
        "dL_uH_std": res_hf_pcb["dL_uH"], "dL_uH_fine": res_hf_fine["dL_uH"],
        "dR_pcb_std": res_hf_pcb["dR_joule_pcb_ohm"], "dR_pcb_fine": res_hf_fine["dR_joule_pcb_ohm"],
    }
    print(f"  Convergence HF 13.56MHz: dL std={res_hf_pcb['dL_uH']:.4f} vs fine={res_hf_fine['dL_uH']:.4f} uH; dR std={res_hf_pcb['dR_joule_pcb_ohm']:.4f} vs fine={res_hf_fine['dR_joule_pcb_ohm']:.4f} Ohm", flush=True)

    print("\n=== PART 3: EXTERNAL METAL PLATE (Al 1mm) SWEEP ===", flush=True)
    z_list = [2.0, 5.0, 10.0, 20.0]
    for z_mm in z_list:
        t_m = time.time()
        m_met = build_mesh(metal_z_mm=z_mm, ferrite_below_metal=False, maxh_global=0.011, maxh_local=0.0045)
        f_met = HCurl(m_met, order=2, complex=True, dirichlet="outer")
        as_hf = build_As_hcurl(m_met, f_met, mid_hf, dl_hf)
        as_lf = build_As_hcurl(m_met, f_met, mid_lf, dl_lf)

        entry = {"ne": m_met.ne, "ndof": f_met.ndof}
        ar_hf, r_hf = solve_case(m_met, f_met, as_hf, 13.56e6, mid_hf, dl_hf, mid_lf, dl_lf, has_metal=True)
        L_e = L0_HF + r_hf["dL_uH"]*1e-6
        r_hf["L_eff_uH"] = L_e * 1e6
        r_hf["dL_pct"] = r_hf["dL_uH"] / (L0_HF*1e6) * 100
        r_hf["f0_MHz"] = 1.0 / (2*math.pi*math.sqrt(max(L_e, 1e-9)*136e-12)) / 1e6
        H10_hf, _ = eval_total_H(m_met, ar_hf, np.array([[0.0238, 0.0406, 0.01077]]), mid_hf, dl_hf, 1.0)
        r_hf["H_top10mm_per_A"] = float(H10_hf[0])
        entry["HF_13.56MHz"] = r_hf

        for fk in (125.0, 200.0, 300.0, 500.0):
            ar_lf, r_lf = solve_case(m_met, f_met, as_lf, fk*1e3, mid_lf, dl_lf, mid_hf, dl_hf, has_metal=True)
            L_e_lf = L0_LF + r_lf["dL_uH"]*1e-6
            r_lf["L_eff_uH"] = L_e_lf * 1e6
            r_lf["dL_pct"] = r_lf["dL_uH"] / (L0_LF*1e6) * 100
            H10_lf, _ = eval_total_H(m_met, ar_lf, np.array([[0.0229, 0.0143, 0.01077]]), mid_lf, dl_lf, 1.0)
            r_lf["H_top10mm_per_A"] = float(H10_lf[0])
            entry[f"LF_{int(fk)}kHz"] = r_lf

        all_results["metal_sweep"][f"z_{int(z_mm)}mm"] = entry
        print(f"  Al @ z={z_mm:4.1f}mm ({time.time()-t_m:.1f}s): HF dL={r_hf['dL_pct']:+6.2f}% (f0={r_hf['f0_MHz']:.2f}MHz, dR={r_hf['dR_joule_tot_ohm']:.3f} Ohm) | LF125 dL={entry['LF_125kHz']['dL_pct']:+6.2f}% (dR={entry['LF_125kHz']['dR_joule_tot_ohm']:.2f} Ohm) | LF500 dL={entry['LF_500kHz']['dL_pct']:+6.2f}% (dR={entry['LF_500kHz']['dR_joule_tot_ohm']:.2f} Ohm)", flush=True)

    print("\n=== PART 4: FERRITE SHEET (0.3mm, mu_r=120) RESCUE ===", flush=True)
    for z_mm in (2.0, 5.0):
        t_f = time.time()
        m_fer = build_mesh(metal_z_mm=z_mm, ferrite_below_metal=True, maxh_global=0.011, maxh_local=0.0045)
        f_fer = HCurl(m_fer, order=2, complex=True, dirichlet="outer")
        as_hf = build_As_hcurl(m_fer, f_fer, mid_hf, dl_hf)
        as_lf = build_As_hcurl(m_fer, f_fer, mid_lf, dl_lf)
        entry = {"ne": m_fer.ne, "ndof": f_fer.ndof}

        ar_hf, r_hf = solve_case(m_fer, f_fer, as_hf, 13.56e6, mid_hf, dl_hf, mid_lf, dl_lf, has_metal=True, has_ferrite=True, mu_r_ferrite=120.0)
        L_e = L0_HF + r_hf["dL_uH"]*1e-6
        r_hf["L_eff_uH"] = L_e * 1e6
        r_hf["dL_pct"] = r_hf["dL_uH"] / (L0_HF*1e6) * 100
        r_hf["f0_MHz"] = 1.0 / (2*math.pi*math.sqrt(max(L_e, 1e-9)*136e-12)) / 1e6
        H10_hf, _ = eval_total_H(m_fer, ar_hf, np.array([[0.0238, 0.0406, 0.01077]]), mid_hf, dl_hf, 1.0)
        r_hf["H_top10mm_per_A"] = float(H10_hf[0])
        entry["HF_13.56MHz"] = r_hf

        for fk in (125.0, 500.0):
            ar_lf, r_lf = solve_case(m_fer, f_fer, as_lf, fk*1e3, mid_lf, dl_lf, mid_hf, dl_hf, has_metal=True, has_ferrite=True, mu_r_ferrite=120.0)
            L_e_lf = L0_LF + r_lf["dL_uH"]*1e-6
            r_lf["L_eff_uH"] = L_e_lf * 1e6
            r_lf["dL_pct"] = r_lf["dL_uH"] / (L0_LF*1e6) * 100
            H10_lf, _ = eval_total_H(m_fer, ar_lf, np.array([[0.0229, 0.0143, 0.01077]]), mid_lf, dl_lf, 1.0)
            r_lf["H_top10mm_per_A"] = float(H10_lf[0])
            entry[f"LF_{int(fk)}kHz"] = r_lf

        all_results["ferrite_rescue"][f"z_{int(z_mm)}mm"] = entry
        print(f"  Al+Ferrite @ z={z_mm:4.1f}mm ({time.time()-t_f:.1f}s): HF dL={r_hf['dL_pct']:+6.2f}% (f0={r_hf['f0_MHz']:.2f}MHz, dR_met={r_hf['dR_joule_metal_ohm']:.4f} Ohm) | LF125 dL={entry['LF_125kHz']['dL_pct']:+6.2f}% (dR_met={entry['LF_125kHz']['dR_joule_metal_ohm']:.3f} Ohm) | LF500 dL={entry['LF_500kHz']['dL_pct']:+6.2f}%", flush=True)

    fig, axes = plt.subplots(1, 3, figsize=(16, 4.6), dpi=160)
    zs = [2, 5, 10, 20]
    hf_dL = [all_results["metal_sweep"][f"z_{z}mm"]["HF_13.56MHz"]["dL_pct"] for z in zs]
    lf125_dL = [all_results["metal_sweep"][f"z_{z}mm"]["LF_125kHz"]["dL_pct"] for z in zs]
    lf300_dL = [all_results["metal_sweep"][f"z_{z}mm"]["LF_300kHz"]["dL_pct"] for z in zs]
    lf500_dL = [all_results["metal_sweep"][f"z_{z}mm"]["LF_500kHz"]["dL_pct"] for z in zs]

    axes[0].plot(zs, hf_dL, "o-", lw=2, label="HF 13.56 MHz (Al)")
    axes[0].plot(zs, lf500_dL, "s-", lw=2, label="LF 500 kHz (Al)")
    axes[0].plot(zs, lf300_dL, "^-", lw=2, label="LF 300 kHz (Al)")
    axes[0].plot(zs, lf125_dL, "d-", lw=2, label="LF 125 kHz (Al)")
    axes[0].plot([2, 5], [all_results["ferrite_rescue"][f"z_{z}mm"]["HF_13.56MHz"]["dL_pct"] for z in (2, 5)], "o--", color="tab:green", lw=2, label="HF + 0.3mm Ferrite")
    axes[0].axhline(all_results["pcb_only"]["HF_13.56MHz"]["dL_pct"], color="gray", ls=":", label="PCB Cu only (HF)")
    axes[0].set_title("Inductance Shift dL (%) vs Aluminum Distance")
    axes[0].set_xlabel("Distance z from Bottom Copper to Al Plate (mm)")
    axes[0].set_ylabel("dL / L0 (%)"); axes[0].grid(True, alpha=0.3); axes[0].legend(fontsize=8)

    hf_f0 = [all_results["metal_sweep"][f"z_{z}mm"]["HF_13.56MHz"]["f0_MHz"] for z in zs]
    hf_f0_fer = [all_results["ferrite_rescue"][f"z_{z}mm"]["HF_13.56MHz"]["f0_MHz"] for z in (2, 5)]
    axes[1].plot(zs, hf_f0, "ro-", lw=2, label="HF + Aluminum Plate")
    axes[1].plot([2, 5], hf_f0_fer, "go--", lw=2, label="HF + 0.3mm Ferrite + Al")
    axes[1].axhline(13.56, color="black", ls="--", lw=1.2, label="13.56 MHz Target")
    axes[1].axhline(all_results["pcb_only"]["HF_13.56MHz"]["f0_pcb_MHz"], color="blue", ls=":", lw=1.2, label="Free PCB (No Metal)")
    axes[1].set_title("HF Resonant Frequency f0 vs Metal Distance")
    axes[1].set_xlabel("Distance z to Al Plate (mm)"); axes[1].set_ylabel("Resonant Frequency f0 (MHz)")
    axes[1].grid(True, alpha=0.3); axes[1].legend(fontsize=8)

    hf_dR = [all_results["metal_sweep"][f"z_{z}mm"]["HF_13.56MHz"]["dR_joule_metal_ohm"] for z in zs]
    lf125_dR = [all_results["metal_sweep"][f"z_{z}mm"]["LF_125kHz"]["dR_joule_metal_ohm"] for z in zs]
    lf500_dR = [all_results["metal_sweep"][f"z_{z}mm"]["LF_500kHz"]["dR_joule_metal_ohm"] for z in zs]
    axes[2].plot(zs, lf500_dR, "s-", lw=2, label="LF 500 kHz dR_metal")
    axes[2].plot(zs, lf125_dR, "d-", lw=2, label="LF 125 kHz dR_metal")
    axes[2].plot(zs, hf_dR, "o-", lw=2, label="HF 13.56 MHz dR_metal")
    axes[2].set_title("Added Eddy-Current Resistance dR_metal (Ohm)")
    axes[2].set_xlabel("Distance z to Al Plate (mm)"); axes[2].set_ylabel("dR_metal (Ohm)")
    axes[2].grid(True, alpha=0.3); axes[2].legend(fontsize=8)

    plt.tight_layout()
    plt.savefig(os.path.join(OUT_DIR, "3D_metal_detuning_and_ferrite_rescue.png"), dpi=160)
    plt.close(fig)

with open(os.path.join(OUT_DIR, "results_3d_maxwell.json"), "w") as f:
    json.dump(all_results, f, indent=2)
print("\nALL 3D MAXWELL SIMULATIONS & PLOTS COMPLETED!", flush=True)
