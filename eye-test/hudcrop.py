from PIL import Image
im = Image.open(r'D:\嘎嘎大鱼\eye-test\hud_shot.png').convert('RGB')
im.crop((1250, 560, 1650, 880)).save(r'D:\嘎嘎大鱼\eye-test\hud_crop.png')
print('crop ok')
