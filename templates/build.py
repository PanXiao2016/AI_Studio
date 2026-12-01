# -*- coding: utf-8 -*-
"""生成 T2V / Ref2V 的 API 模板，并用 /object_info 预检。"""
import json, os, urllib.request

BASE="http://127.0.0.1:8188"
OUT=os.path.dirname(os.path.abspath(__file__))
with urllib.request.urlopen(BASE+"/object_info",timeout=120) as r: OI=json.loads(r.read())

def check(api,name):
    errs=[]
    for nid,n in api.items():
        t=n["class_type"]
        if t not in OI: errs.append(f"{nid}: 类不存在 {t}"); continue
        req=OI[t]["input"]["required"]; opt=OI[t].get("input",{}).get("optional",{})
        for k,v in n["inputs"].items():
            if k not in req and k not in opt: errs.append(f"{nid}.{t}: 未知输入 {k}")
            if isinstance(v,list) and len(v)==2 and isinstance(v[0],str):
                if v[0] not in api: errs.append(f"{nid}.{t}.{k}: 指向不存在的节点 {v[0]}")
    print(f"{name}: nodes={len(api)} errors={errs if errs else 'NONE'}")
    return errs

POS="masterpiece, best quality, cinematic lighting, highly detailed, smooth camera movement"
NEG="lowres, bad anatomy, blurry, static, watermark, text, jpeg artifacts"

def t2v():
    a={}
    a["1"]={"class_type":"UnetLoaderGGUF","inputs":{"unet_name":"DasiwaWAN22I2V14BTastysinV8_q4High.gguf"}}
    a["2"]={"class_type":"UnetLoaderGGUF","inputs":{"unet_name":"DasiwaWAN22I2V14BTastysinV8_q4Low.gguf"}}
    a["3"]={"class_type":"LoraLoaderModelOnly","inputs":{"model":["1",0],"lora_name":"high_noise_model.safetensors","strength_model":1.0}}
    a["4"]={"class_type":"LoraLoaderModelOnly","inputs":{"model":["2",0],"lora_name":"low_noise_model.safetensors","strength_model":1.0}}
    a["5"]={"class_type":"ModelSamplingSD3","inputs":{"model":["3",0],"shift":5.0}}
    a["6"]={"class_type":"ModelSamplingSD3","inputs":{"model":["4",0],"shift":5.0}}
    a["7"]={"class_type":"CLIPLoader","inputs":{"clip_name":"umt5_xxl_fp8_e4m3fn_scaled.safetensors","type":"wan"}}
    a["8"]={"class_type":"CLIPTextEncode","inputs":{"clip":["7",0],"text":POS}}
    a["9"]={"class_type":"CLIPTextEncode","inputs":{"clip":["7",0],"text":NEG}}
    a["10"]={"class_type":"EmptyHunyuanLatentVideo","inputs":{"width":480,"height":832,"length":49,"batch_size":1}}
    a["11"]={"class_type":"KSamplerAdvanced","inputs":{"model":["5",0],"positive":["8",0],"negative":["9",0],"latent_image":["10",0],
        "add_noise":"enable","noise_seed":666666,"steps":4,"cfg":1.0,"sampler_name":"euler","scheduler":"simple",
        "start_at_step":0,"end_at_step":2,"return_with_leftover_noise":"enable"}}
    a["12"]={"class_type":"KSamplerAdvanced","inputs":{"model":["6",0],"positive":["8",0],"negative":["9",0],"latent_image":["11",0],
        "add_noise":"disable","noise_seed":0,"steps":4,"cfg":1.0,"sampler_name":"euler","scheduler":"simple",
        "start_at_step":2,"end_at_step":10000,"return_with_leftover_noise":"disable"}}
    a["13"]={"class_type":"VAELoader","inputs":{"vae_name":"wan_2.1_vae.safetensors"}}
    a["14"]={"class_type":"VAEDecode","inputs":{"samples":["12",0],"vae":["13",0]}}
    a["15"]={"class_type":"RIFE VFI","inputs":{"frames":["14",0],"ckpt_name":"rife49.pth","clear_cache_after_n_frames":10,
        "multiplier":4,"fast_mode":True,"ensemble":True,"scale_factor":1.0,"dtype":"float16","torch_compile":False,"batch_size":1}}
    a["16"]={"class_type":"Video_Upscale_With_Model","inputs":{"images":["15",0],"model_name":"RealESRGAN_x4plus_anime_6B.pth",
        "upscale_method":"bicubic","factor":2.0,"device_strategy":"auto"}}
    a["17"]={"class_type":"VHS_VideoCombine","inputs":{"images":["16",0],"frame_rate":64,"loop_count":0,
        "filename_prefix":"T2V_Wan22","format":"video/h264-mp4","pingpong":False,"save_output":True}}
    return a

def ref2v():
    a={}
    a["1"]={"class_type":"UNETLoader","inputs":{"unet_name":"dasiwa_minimax_h3_ref2va_v4_pruned_turbo_w4a8.safetensors","weight_dtype":"default"}}
    a["2"]={"class_type":"CLIPLoader","inputs":{"clip_name":"qwen3vl_8b_int8_convrot.safetensors","type":"minimax"}}
    a["3"]={"class_type":"VAELoader","inputs":{"vae_name":"minimax_h3_video_vae_int8_convrot.safetensors"}}
    a["4"]={"class_type":"VAELoader","inputs":{"vae_name":"minimax_h3_audio_vae_fp32.safetensors"}}
    a["5"]={"class_type":"LoadImageOutput","inputs":{"image":"Keyframes/Velina_480x832_00001_.png [output]"}}
    a["6"]={"class_type":"MiniMaxH3ReferenceToVideo","inputs":{"clip":["2",0],
        "prompt":"a girl standing in a sunlit room, gentle motion, cinematic",
        "width":480,"height":832,"length":124,"ref_image_size":"match",
        "vae":["3",0],"audio_vae":["4",0],"ref_images":[["5",0]]}}
    a["7"]={"class_type":"BasicGuider","inputs":{"model":["1",0],"conditioning":["6",0]}}
    a["8"]={"class_type":"KSamplerSelect","inputs":{"sampler_name":"res_multistep"}}
    a["9"]={"class_type":"BasicScheduler","inputs":{"model":["1",0],"scheduler":"simple","steps":4,"denoise":1.0}}
    a["10"]={"class_type":"RandomNoise","inputs":{"noise_seed":666666}}
    a["11"]={"class_type":"SamplerCustomAdvanced","inputs":{"noise":["10",0],"guider":["7",0],"sampler":["8",0],
        "sigmas":["9",0],"latent_image":["6",1]}}
    a["12"]={"class_type":"VAEDecode","inputs":{"samples":["11",0],"vae":["3",0]}}
    a["13"]={"class_type":"VAEDecodeAudio","inputs":{"samples":["11",0],"vae":["4",0]}}
    a["14"]={"class_type":"VHS_VideoCombine","inputs":{"images":["12",0],"audio":["13",0],"frame_rate":24,"loop_count":0,
        "filename_prefix":"Ref2V_H3","format":"video/h264-mp4","pingpong":False,"save_output":True}}
    return a

for name,fn in (("t2v_wan22.json",t2v),("ref2v_h3.json",ref2v)):
    api=fn(); errs=check(api,name)
    if not errs:
        json.dump(api,open(os.path.join(OUT,name),"w",encoding="utf-8"),ensure_ascii=False,indent=2)
        print("  ->",os.path.join(OUT,name))
