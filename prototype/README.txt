Heart explainer pipeline (topic -> storyboard JSON -> TTS timing -> HTML scene -> frames -> mp4)

Setup:   npm install gsap @fontsource/inter ; pip install kokoro-onnx soundfile playwright
         download kokoro-v1.0.onnx + voices-v1.0.bin from github.com/thewh1teagle/kokoro-onnx releases
         (edit the two paths at the top of build_audio.py)
Run:     python3 build_audio.py   # narration + timeline.json/js (audio-first timing)
         python3 render.py        # headless Chrome frame capture (edit executable_path for your Chrome)
         ffmpeg -framerate 30 -i frames/%05d.jpg -i audio.wav -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac out.mp4
Preview: python3 preview.py 3 11 24   # screenshots at those timestamps
