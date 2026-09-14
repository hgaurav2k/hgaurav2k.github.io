"""Top camera mount for the ABC station: clamps to the 3030 post F with one M6 bolt + T-nut,
holds an Intel RealSense D405 (2x M3, 20 mm apart) looking 60 deg below horizontal,
camera centre ~86 mm forward of the post axis.

Coordinate frame (mm): x = across the post (left/right), y = forward (toward the workspace),
z = up. Post axis at x=y=0; post front face at y=15.
"""
import numpy as np, trimesh
from trimesh.creation import box, cylinder
from trimesh.transformations import rotation_matrix as rot, translation_matrix as tr

# ---- parameters ----
POST_FACE_Y = 15.0        # 3030 post half-width
PLATE_W, PLATE_H, PLATE_T = 30.0, 60.0, 6.0   # back plate
KEY_W, KEY_D = 7.6, 2.0                       # rib that keys into the 8 mm T-slot
BOLT_Z, BOLT_D = 20.0, 6.5                    # M6 clearance, height above plate bottom
ARM_W, ARM_T = 30.0, 8.0
TILT = np.radians(30.0)                       # camera plate tilt from horizontal (front edge HIGH)
CAM_PLATE_L, CAM_PLATE_W, CAM_PLATE_T = 50.0, 60.0, 5.0
HOLE_M3, HOLE_PITCH = 3.4, 20.0
CAM_D = 23.0
CAM_FWD_TARGET = 86.0                         # camera centre forward of post axis (from sim)

t = np.array([0, np.cos(TILT), np.sin(TILT)])    # along the camera plate, rear->front (rising)
n = np.array([0, np.sin(TILT), -np.cos(TILT)])   # underside normal = camera look direction (60 deg below horizontal, forward)
assert abs(t@n) < 1e-9

# choose the plate rear-edge point so the camera centre lands at y = CAM_FWD_TARGET
rear_z = 95.0
# camera centre = rear + (L/2) t + (T/2 + D/2) n   -> solve for rear_y
cam_offset = (CAM_PLATE_L/2)*t + (CAM_PLATE_T/2 + CAM_D/2)*n
rear_y = CAM_FWD_TARGET - cam_offset[1]
rear = np.array([0, rear_y, rear_z])
plate_c = rear + (CAM_PLATE_L/2)*t
cam_c = rear + cam_offset

def frame(origin, tdir, ndir):
    """4x4 transform whose local x=(1,0,0), y=tdir, z=-ndir (so +z points away from camera)."""
    x = np.array([1,0,0.]); y = tdir; z = -ndir
    M = np.eye(4); M[:3,0]=x; M[:3,1]=y; M[:3,2]=z; M[:3,3]=origin; return M

parts = []
# back plate on the post face
bp = box([PLATE_W, PLATE_T, PLATE_H]); bp.apply_translation([0, POST_FACE_Y+PLATE_T/2, PLATE_H/2]); parts.append(bp)
key = box([KEY_W, KEY_D+0.01, PLATE_H]); key.apply_translation([0, POST_FACE_Y-KEY_D/2+0.005, PLATE_H/2]); parts.append(key)
# arm: bar from the top of the back plate to the rear edge of the camera plate
a0 = np.array([0, POST_FACE_Y+PLATE_T/2, PLATE_H-ARM_T/2])
a1 = rear + (ARM_T/2)*(-n)*0 + np.array([0, 0, 0])
d = a1-a0; L = np.linalg.norm(d); d/=L
arm = box([ARM_W, ARM_T, L+ARM_T])
# align local z to d
z = d; y = np.cross(z, [1,0,0]); y/=np.linalg.norm(y); x = np.cross(y,z)
M = np.eye(4); M[:3,0]=x; M[:3,1]=y; M[:3,2]=z; M[:3,3]=(a0+a1)/2
arm.apply_transform(M); parts.append(arm)
# camera plate
cp = box([CAM_PLATE_W, CAM_PLATE_L, CAM_PLATE_T]); cp.apply_transform(frame(plate_c, t, n)); parts.append(cp)

body = trimesh.boolean.union(parts, engine='manifold')

# holes
cuts = []
b = cylinder(radius=BOLT_D/2, height=40, sections=48); b.apply_transform(rot(np.pi/2,[1,0,0])); b.apply_translation([0, POST_FACE_Y+PLATE_T/2, BOLT_Z]); cuts.append(b)
for sx in (-HOLE_PITCH/2, HOLE_PITCH/2):
    h = cylinder(radius=HOLE_M3/2, height=30, sections=32)
    h.apply_transform(frame(plate_c + np.array([sx,0,0]), t, n)); cuts.append(h)
mount = trimesh.boolean.difference([body, trimesh.boolean.union(cuts, engine='manifold')], engine='manifold')

# camera dummy for the check render
cam = box([42, 42, CAM_D]); cam.apply_transform(frame(cam_c, t, n))
post = box([30, 30, 200]); post.apply_translation([0,0,-40])
print('watertight:', mount.is_watertight, ' volume cm3:', round(mount.volume/1000,1))
print('camera centre (x,y,z):', cam_c.round(1), ' bolt at z =', BOLT_Z, ' look dir:', n.round(3))
mount.export('/home/claude/work/cad/top_camera_mount.stl')
scene = trimesh.Scene([mount, cam, post]); 
import json; json.dump({'cam_c':cam_c.tolist()}, open('/home/claude/work/cad/meta.json','w'))
# quick renders via matplotlib projections
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
fig, axes = plt.subplots(1,3, figsize=(15,5))
for ax,(i,j,title) in zip(axes, [(1,2,'side (y fwd, z up)'),(0,2,'front (x, z)'),(0,1,'top (x, y)')]):
    for m,c in [(post,'#bbb'),(mount,'#222'),(cam,'#3a7')]:
        v=m.vertices; f=m.faces
        ax.triplot(v[:,i], v[:,j], f, lw=0.2, color=c)
    ax.set_aspect('equal'); ax.set_title(title); ax.grid(True, lw=0.3)
plt.tight_layout(); plt.savefig('/home/claude/work/cad/check.png', dpi=110)
