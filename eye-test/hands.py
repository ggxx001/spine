
import ctypes, time
u = ctypes.windll.user32
class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
def pos():
    p = POINT(); u.GetCursorPos(ctypes.byref(p)); return (p.x, p.y)
print("before", pos())
# move to empty desktop area (right of the dsh window edge is occupied; use bottom-left desktop)
u.SetCursorPos(120, 1300)
time.sleep(0.15)
print("moved ", pos())
# harmless click on blank desktop
u.mouse_event(0x0002, 0, 0, 0, 0); u.mouse_event(0x0004, 0, 0, 0, 0)
time.sleep(0.2)
print("after-click", pos())
