from PIL import Image
im = Image.open(r'D:\嘎嘎大鱼\eye-test\upload_state.jpg').convert('RGB')
w = 900
im.resize((w, int(im.height*w/im.width)), Image.LANCZOS).save(r'D:\嘎嘎大鱼\eye-test\upload_state_small.jpg', quality=72)
print(im.size)
