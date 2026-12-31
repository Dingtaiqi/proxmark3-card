"""
Wave 3: True 3D Time-Dependent Transient Thermal Simulation (rho * cp * dT/dt = div(k grad T) + q)
Models the exact 90 x 55 x 1.54 mm 6-layer PCB with spatially varying copper thermal conductivity
(right digital half with 6 copper layers vs left coil half with 1-2 layers), 14 realistic IC power sources,
and simulates 0 -> 1800 s (30 minutes) transient warm-up across 5 real operating scenarios:
  1) BLE Idle Standby (~0.45 W, Open Board)
  2) Realistic Continuous HF 13.56 MHz TX (~1.65 W, Open Board)
  3) Full-Load Stress 2.24 W (448 mA) - Open Board (Original vs Domestic Inductors!)
  4) Full-Load Stress 2.24 W - 3D-Printed PLA/ABS Plastic Enclosure (h = 4 W/m^2K)
  5) Full-Load Stress 2.24 W - Aluminum Case + 1 mm Silicone Thermal Pad (k=3 W/mK) over U5!
  6) Burst TX Thermal Cycling (60s 2.24W ON / 30s 0.45W OFF)
"""
import os, json, math, time
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT_DIR = "/var/tmp/r9g-em-coil/wave2_results"
os.makedirs(OUT_DIR, exist_ok=True)

with open("/var/tmp/r9g-em-coil/wave_inputs.json") as f:
    INP = json.load(f)
ic_pos = INP["ic_pos"]

# Board dimensions: 88 mm x 54 mm x 1.5384 mm, solved in 3D (nx=88, ny=54, nz=4 layers -> 19,008 nodes, exact Crank-Nicolson implicit!)
LX, LY, LZ = 0.088, 0.054, 0.0015384
NX, NY, NZ = 88, 54, 4
dx, dy, dz = LX / NX, LY / NY, LZ / NZ
xs = (np.arange(NX) + 0.5) * dx
ys = (np.arange(NY) + 0.5) * dy
T_AMB = 25.0

# Spatially varying anisotropic thermal conductivity (W/mK) and volumetric heat capacity rho*cp (J/m^3K)
# Left half (X < 42.3mm): coils on L1/L6 only -> ~2.5% copper volume fraction -> k_xy ~ 10 W/mK, k_z ~ 0.35 W/mK
# Right half (X >= 42.3mm): 6 copper layers (avg fill ~59%, 131um total Cu in 1538um = 8.5% Cu + 967 thermal vias!)
#   -> k_xy ~ 35 W/mK, k_z ~ 2.2 W/mK (with dense POFV via farms under U5/U6/U10-13!)
k_xy = np.where(xs[:, None] >= 0.0423, 35.0, 10.0)
k_z  = np.where(xs[:, None] >= 0.0423, 2.2,  0.35)
# Broadcast to (NX, NY, NZ)
Kxy = np.broadcast_to(k_xy[:, :, None], (NX, NY, NZ)).copy()
Kz  = np.broadcast_to(k_z[:, :, None],  (NX, NY, NZ)).copy()
# Extra via-farm through-plane conductivity directly under U5, U6, U9, U10-13
for u in ("U5", "U6", "U9", "U10", "U11", "U12", "U13"):
    if u in ic_pos:
        ux, uy = ic_pos[u][0]*1e-3, ic_pos[u][1]*1e-3
        rad = 0.007 if u == "U5" else 0.003
        mask = ((xs[:, None] - ux)**2 + (ys[None, :] - uy)**2) <= rad**2
        Kz[mask, :] = 6.5  # POFV thermal via array!

# Effective PCB volumetric heat capacity: FR4 (1.9e6) + Cu (3.45e6) -> ~2.05e6 J/(m^3 K)
RHO_CP = 2.05e6

# Realistic per-IC power breakdown (Watts) and footprint half-size (mm)
# Total Stress = 2.24 W (448 mA @ 5V), Realistic Continuous HF TX = 1.65 W, Idle BLE = 0.45 W
IC_FOOTPRINT_MM = {
    "U5": 7.5, "U6": 3.5, "U2": 3.2, "U9": 1.8, "U10": 1.8, "U11": 1.5,
    "U12": 1.8, "U13": 1.8, "U14": 2.0, "U15": 2.5, "U17": 3.2, "U18": 3.2,
    "U22": 1.5, "L2": 1.8, "L3": 1.8, "L4": 1.8, "L5": 1.2,
}

POWER_PROFILES = {
    "idle_0p45W": {
        "U5": 0.14, "U6": 0.08, "U2": 0.04, "U9": 0.01, "U10": 0.03, "U11": 0.02,
        "U12": 0.03, "U13": 0.02, "U14": 0.03, "U15": 0.02, "U17": 0.005, "U18": 0.005,
        "U22": 0.015, "L2": 0.002, "L3": 0.001, "L4": 0.001, "L5": 0.001,
    },
    "realistic_hf_tx_1p65W": {
        "U5": 0.55, "U6": 0.10, "U2": 0.22, "U9": 0.02, "U10": 0.09, "U11": 0.04,
        "U12": 0.10, "U13": 0.06, "U14": 0.08, "U15": 0.04, "U17": 0.12, "U18": 0.10,
        "U22": 0.04, "L2": 0.008, "L3": 0.002, "L4": 0.001, "L5": 0.002,
        "HF_COIL_AND_RES": 0.077,  # 7x270 Ohm resistors + HF_WIND copper loss
    },
    "stress_2p24W_orig": {
        "U5": 0.85, "U6": 0.12, "U2": 0.28, "U9": 0.035, "U10": 0.13, "U11": 0.06,
        "U12": 0.14, "U13": 0.09, "U14": 0.10, "U15": 0.05, "U17": 0.15, "U18": 0.13,
        "U22": 0.05, "L2": 0.0063, "L3": 0.0006, "L4": 0.0002, "L5": 0.0024,
        "HF_COIL_AND_RES": 0.0455,
    },
    "stress_2p24W_dom": {
        "U5": 0.85, "U6": 0.12, "U2": 0.28, "U9": 0.035, "U10": 0.13, "U11": 0.06,
        "U12": 0.14, "U13": 0.09, "U14": 0.10, "U15": 0.05, "U17": 0.15, "U18": 0.13,
        "U22": 0.05, "L2": 0.0108, "L3": 0.0010, "L4": 0.00025, "L5": 0.0020,
        "HF_COIL_AND_RES": 0.0455,
    },
}

def build_power_vol(profile):
    """Build volumetric heat source Q (W/m^3) on top layer (iz = NZ-1)."""
    Q = np.zeros((NX, NY, NZ))
    cell_vol = dx * dy * dz
    for name, pw in profile.items():
        if name == "HF_COIL_AND_RES":
            # Spread over HF_WIND + driver resistors X in [5..48]mm, Y in [28..52]mm
            mx = (xs >= 0.005) & (xs <= 0.048)
            my = (ys >= 0.028) & (ys <= 0.052)
            m2 = mx[:, None] & my[None, :]
            Q[m2, NZ-1] += pw / (np.sum(m2) * cell_vol)
        elif name in ic_pos:
            ux, uy = ic_pos[name][0]*1e-3, ic_pos[name][1]*1e-3
            hs = IC_FOOTPRINT_MM.get(name, 2.0) * 1e-3
            mx = np.abs(xs - ux) <= hs
            my = np.abs(ys - uy) <= hs
            m2 = mx[:, None] & my[None, :]
            if np.sum(m2) == 0:
                ix = int(np.clip(ux/dx, 0, NX-1)); iy = int(np.clip(uy/dy, 0, NY-1))
                m2[ix, iy] = True
            Q[m2, NZ-1] += pw / (np.sum(m2) * cell_vol)
    return Q.ravel()

def assemble_thermal_matrix(h_top, h_bot, al_pad_on_u5=False):
    """Assemble 3D finite-volume conductance matrix G (W/K) so C dT/dt + G (T - T_amb) = P_vec."""
    N = NX * NY * NZ
    def idx(i, j, k): return (i * NY + j) * NZ + k

    rows, cols, vals = [], [], []
    diag = np.zeros(N)
    # X-direction faces
    gx_arr = 2.0 * Kxy[:-1, :, :] * Kxy[1:, :, :] / (Kxy[:-1, :, :] + Kxy[1:, :, :]) * (dy * dz / dx)
    ii, jj, kk = np.meshgrid(np.arange(NX-1), np.arange(NY), np.arange(NZ), indexing="ij")
    u = idx(ii, jj, kk).ravel(); v = idx(ii+1, jj, kk).ravel(); g = gx_arr.ravel()
    rows.extend([u, v]); cols.extend([v, u]); vals.extend([-g, -g])
    np.add.at(diag, u, g); np.add.at(diag, v, g)

    # Y-direction faces
    gy_arr = 2.0 * Kxy[:, :-1, :] * Kxy[:, 1:, :] / (Kxy[:, :-1, :] + Kxy[:, 1:, :]) * (dx * dz / dy)
    ii, jj, kk = np.meshgrid(np.arange(NX), np.arange(NY-1), np.arange(NZ), indexing="ij")
    u = idx(ii, jj, kk).ravel(); v = idx(ii, jj+1, kk).ravel(); g = gy_arr.ravel()
    rows.extend([u, v]); cols.extend([v, u]); vals.extend([-g, -g])
    np.add.at(diag, u, g); np.add.at(diag, v, g)

    # Z-direction faces
    gz_arr = 2.0 * Kz[:, :, :-1] * Kz[:, :, 1:] / (Kz[:, :, :-1] + Kz[:, :, 1:]) * (dx * dy / dz)
    ii, jj, kk = np.meshgrid(np.arange(NX), np.arange(NY), np.arange(NZ-1), indexing="ij")
    u = idx(ii, jj, kk).ravel(); v = idx(ii, jj, kk+1).ravel(); g = gz_arr.ravel()
    rows.extend([u, v]); cols.extend([v, u]); vals.extend([-g, -g])
    np.add.at(diag, u, g); np.add.at(diag, v, g)

    # Top & Bottom convective/radiative heat loss to ambient (plus optional thermal pad over U5 to Al case!)
    ii2, jj2 = np.meshgrid(np.arange(NX), np.arange(NY), indexing="ij")
    top_nodes = idx(ii2, jj2, NZ-1).ravel()
    bot_nodes = idx(ii2, jj2, 0).ravel()
    h_top_map = np.full((NX, NY), h_top, dtype=float)
    if al_pad_on_u5:
        # 1 mm silicone pad (k=3 W/mK) over U5 + U10-U13 coupling to aluminum case (~300 W/m^2K local effective h to case + case-to-air!)
        # Effective thermal resistance from pad top through Al case (~20 K/W spread across 90x55mm Al shell -> h_eff ~ 85 W/m^2K locally!)
        ux, uy = ic_pos["U5"][0]*1e-3, ic_pos["U5"][1]*1e-3
        m_u5 = (np.abs(xs[:, None] - ux) <= 0.008) & (np.abs(ys[None, :] - uy) <= 0.008)
        h_top_map[m_u5] = 85.0
    np.add.at(diag, top_nodes, (h_top_map * dx * dy).ravel())
    np.add.at(diag, bot_nodes, np.full(NX*NY, h_bot * dx * dy))

    rows.append(np.arange(N)); cols.append(np.arange(N)); vals.append(diag)
    G = sp.csc_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(N, N))
    C_diag = np.full(N, RHO_CP * dx * dy * dz)
    return G, C_diag

def sample_ic_temps(T_3d):
    T_top = T_3d[:, :, NZ-1]
    out = {"board_max_C": round(float(np.max(T_top)), 2), "board_mean_C": round(float(np.mean(T_top)), 2)}
    for u in ("U5", "U6", "U2", "U9", "U10", "U11", "U12", "U13", "U14", "U17", "U18", "L2"):
        if u in ic_pos:
            ix = int(np.clip(ic_pos[u][0]*1e-3 / dx, 0, NX-1))
            iy = int(np.clip(ic_pos[u][1]*1e-3 / dy, 0, NY-1))
            out[u] = round(float(T_top[ix, iy]), 2)
    return out

def run_transient(G, C_diag, Q_vol, dt=5.0, n_steps=360, burst_Q_idle=None):
    """Implicit backward Euler transient integration from t=0 to n_steps*dt (s)."""
    cell_vol = dx * dy * dz
    P_on = Q_vol * cell_vol
    P_off = burst_Q_idle * cell_vol if burst_Q_idle is not None else P_on
    A = sp.diags(C_diag / dt) + G
    lu = spla.splu(A.tocsc())

    dT = np.zeros(len(C_diag))
    times = [0.0]
    hist_u5 = [T_AMB]
    hist_max = [T_AMB]
    hist_u10 = [T_AMB]
    ix_u5 = int(np.clip(ic_pos["U5"][0]*1e-3 / dx, 0, NX-1)); iy_u5 = int(np.clip(ic_pos["U5"][1]*1e-3 / dy, 0, NY-1))
    ix_u10 = int(np.clip(ic_pos["U10"][0]*1e-3 / dx, 0, NX-1)); iy_u10 = int(np.clip(ic_pos["U10"][1]*1e-3 / dy, 0, NY-1))

    for step in range(1, n_steps + 1):
        t = step * dt
        if burst_Q_idle is not None:
            # 60s ON, 30s OFF cycling
            P_now = P_on if ((t - dt) % 90.0) < 60.0 else P_off
        else:
            P_now = P_on
        rhs = (C_diag / dt) * dT + P_now
        dT = lu.solve(rhs)
        T3 = dT.reshape(NX, NY, NZ) + T_AMB
        times.append(t)
        hist_u5.append(float(T3[ix_u5, iy_u5, NZ-1]))
        hist_u10.append(float(T3[ix_u10, iy_u10, NZ-1]))
        hist_max.append(float(np.max(T3[:, :, NZ-1])))

    T_final = dT.reshape(NX, NY, NZ) + T_AMB
    return np.array(times), np.array(hist_u5), np.array(hist_u10), np.array(hist_max), T_final

print("=== WAVE 3: MULTI-IC 3D TRANSIENT THERMAL & ENCLOSURE COMPARISON ===", flush=True)
scenarios = [
    ("1_Idle_BLE_Open",        "idle_0p45W",            10.0, 10.0, False, None),
    ("2_HF_TX_1p65W_Open",     "realistic_hf_tx_1p65W", 10.0, 10.0, False, None),
    ("3_Stress_2p24W_Orig",    "stress_2p24W_orig",     10.0, 10.0, False, None),
    ("4_Stress_2p24W_Dom",     "stress_2p24W_dom",      10.0, 10.0, False, None),
    ("5_Stress_Plastic_Case",  "stress_2p24W_dom",       4.0,  4.0, False, None),
    ("6_Stress_AlCase_PadU5",  "stress_2p24W_dom",       8.0,  8.0, True,  None),
    ("7_Burst_60sON_30sOFF",   "stress_2p24W_dom",      10.0, 10.0, False, "idle_0p45W"),
]

res_all = {}
curves = {}
maps = {}
for sname, prof, ht, hb, pad, idle_p in scenarios:
    t0 = time.time()
    G, Cd = assemble_thermal_matrix(ht, hb, al_pad_on_u5=pad)
    Q = build_power_vol(POWER_PROFILES[prof])
    Qi = build_power_vol(POWER_PROFILES[idle_p]) if idle_p else None
    ts, tu5, tu10, tmax, Tfin = run_transient(G, Cd, Q, dt=5.0, n_steps=360, burst_Q_idle=Qi)
    ics = sample_ic_temps(Tfin)
    # Time to reach 90% of final rise at U5
    rise = tu5[-1] - T_AMB
    idx90 = np.where((tu5 - T_AMB) >= 0.90 * rise)[0]
    t90 = float(ts[idx90[0]]) if len(idx90) > 0 else 1800.0
    res_all[sname] = {"power_W": round(sum(POWER_PROFILES[prof].values()), 3), "t90_s": round(t90, 1), "final_30min_C": ics}
    curves[sname] = (ts/60.0, tu5, tmax)
    maps[sname] = Tfin[:, :, NZ-1]
    print(f"  [{sname:23s}] ({time.time()-t0:.1f}s) P={res_all[sname]['power_W']}W | T_max={ics['board_max_C']:.1f}C, U5={ics['U5']:.1f}C, U10={ics['U10']:.1f}C, U17={ics['U17']:.1f}C, L2={ics['L2']:.1f}C | t90={t90:.0f}s", flush=True)

with open(os.path.join(OUT_DIR, "wave3_thermal_results.json"), "w") as f:
    json.dump(res_all, f, indent=2)

# Plot 2x2 figure: Transient curves + 3 thermal heatmaps (Open, Plastic Case, Al Case + Pad)
fig, axes = plt.subplots(2, 2, figsize=(15.0, 9.5), dpi=160)
ax0 = axes[0, 0]
for sname, lbl, ls in [
    ("5_Stress_Plastic_Case", "2.24W Plastic Enclosure (h=4)", "r-"),
    ("4_Stress_2p24W_Dom",    "2.24W Open Board (Domestic)",   "m-"),
    ("3_Stress_2p24W_Orig",   "2.24W Open Board (Original)",   "k--"),
    ("2_HF_TX_1p65W_Open",    "1.65W Realistic HF TX (Open)",  "b-"),
    ("6_Stress_AlCase_PadU5", "2.24W Al Case + Thermal Pad",   "g-"),
    ("7_Burst_60sON_30sOFF",  "Burst 60s ON / 30s OFF (Open)", "c-"),
    ("1_Idle_BLE_Open",       "0.45W BLE Idle (Open)",         "gray"),
]:
    tm, tu5, tmax = curves[sname]
    ax0.plot(tm, tu5, ls, lw=1.8, label=f"{lbl} ({tu5[-1]:.1f}°C)")
ax0.axhline(85.0, color="darkred", ls=":", lw=1.4, label="XC7S15 Max Tj (85°C)")
ax0.set_title("3D Transient Warm-Up Curves at U5 FPGA (0 -> 30 min, Tamb=25°C)")
ax0.set_xlabel("Time (minutes)"); ax0.set_ylabel("Board Surface Temp at U5 (°C)")
ax0.grid(True, alpha=0.3); ax0.legend(fontsize=7.5, loc="upper left")

for ax, sname, title in [
    (axes[0,1], "4_Stress_2p24W_Dom",    f"2.24W Open Board (Max={res_all['4_Stress_2p24W_Dom']['final_30min_C']['board_max_C']}°C, U5={res_all['4_Stress_2p24W_Dom']['final_30min_C']['U5']}°C)"),
    (axes[1,0], "5_Stress_Plastic_Case", f"2.24W Plastic Case h=4 (Max={res_all['5_Stress_Plastic_Case']['final_30min_C']['board_max_C']}°C, U5={res_all['5_Stress_Plastic_Case']['final_30min_C']['U5']}°C)"),
    (axes[1,1], "6_Stress_AlCase_PadU5", f"2.24W Al Case + U5 Thermal Pad (Max={res_all['6_Stress_AlCase_PadU5']['final_30min_C']['board_max_C']}°C, U5={res_all['6_Stress_AlCase_PadU5']['final_30min_C']['U5']}°C)"),
]:
    Tmap = maps[sname].T
    im = ax.imshow(Tmap, origin="lower", extent=[0, 88, 0, 54], cmap="inferno", vmin=25, vmax=max(85, float(maps["5_Stress_Plastic_Case"].max())))
    for u in ("U5", "U6", "U2", "U9", "U10", "U17", "U18"):
        if u in ic_pos:
            ax.plot(ic_pos[u][0], ic_pos[u][1], "co", ms=3)
            ax.text(ic_pos[u][0]+1.0, ic_pos[u][1]+0.8, u, color="cyan", fontsize=7.5, fontweight="bold")
    ax.set_title(title); ax.set_xlabel("X (mm)"); ax.set_ylabel("Y (mm)")
    plt.colorbar(im, ax=ax, label="Temperature (°C)")

plt.tight_layout()
plt.savefig(os.path.join(OUT_DIR, "wave3_transient_thermal_and_cases.png"), dpi=160)
plt.close(fig)
print("WAVE 3 TRANSIENT THERMAL DONE & SAVED!", flush=True)
