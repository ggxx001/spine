
import ctypes, time
u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception as e:
    print("dpi err", e)
class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
def pos():
    p = POINT(); u.GetCursorPos(ctypes.byref(p)); return (p.x, p.y)
print("screen", u.GetSystemMetrics(0), u.GetSystemMetrics(1))
print("before", pos())
for target in [(120,1300), (1280,720), (2400,1400)]:
    u.SetCursorPos(*target); time.sleep(0.12)
    print("want", target, "got", pos())
