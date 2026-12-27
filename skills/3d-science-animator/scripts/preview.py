"""Preview one existing Blender camera timeline in an isolated background process.
Never saves a blend, writes to a new folder only. Use a trusted project with baked caches.
"""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import bpy

def check(condition, message):
    if not condition:
        raise RuntimeError(message)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stage', choices=('motion','eevee','cycles'), required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--percent', type=int, choices=range(10,101), metavar='10..100', default=50)
    p.add_argument('--samples', type=int, default=8)
    p.add_argument('--start', type=int)
    p.add_argument('--end', type=int)
    p.add_argument('--audio', type=Path, help='Full mix starting on the first scene frame')
    p.add_argument('--compute', choices=['METAL','OPTIX','CUDA','HIP','ONEAPI'])
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    check(bpy.app.background and bpy.data.filepath, 'Open a saved production copy in background mode')
    s=bpy.context.scene
    r=s.render
    check(s.camera and not r.use_multiview and not r.use_border, 'Need the full single-view camera frame')
    check(1<=a.samples<=64 and shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Check FFmpeg, FFprobe and samples (1..64)')
    check(not a.audio or a.audio.is_file(), 'Provide the aligned audio file or omit --audio')
    strips=getattr(s.sequence_editor,'strips',getattr(s.sequence_editor,'sequences',()))
    if s.sequence_editor and r.use_sequencer:
        check(all(x.type=='SOUND' for x in strips), 'This camera preview cannot reproduce visual VSE edits')
    first,last=s.frame_start,s.frame_end
    fps=(Fraction(r.fps)/Fraction(str(round(float(r.fps_base),6)))).limit_denominator(100000)
    start=first if a.start is None else a.start
    end=last if a.end is None else a.end
    if a.stage!='motion' and a.end is None:
        end=min(end,start+max(1,round(fps))-1)
    check(0<=first<=start<=end<=last,'Expected a nonnegative subrange of the scene')
    count=end-start+1
    preflight=(r.fps,r.fps_base,s.frame_start,s.frame_end)
    out=a.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    if not a.audio and any(t.type=='SOUND' and not t.mute for t in strips):
        a.audio=out/'scene-mix.wav'
        status=bpy.ops.sound.mixdown('EXEC_DEFAULT',filepath=str(a.audio),container='WAV',codec='PCM',format='S16',**({'channels':'STEREO','mixrate':48000} if 'mixrate' in bpy.ops.sound.mixdown.get_rna_type().properties else {}))
        # The mixer may still be flushing its file after the background operator returns.
        cutoff=time.monotonic()+max(15.0,(last-first+1)/float(fps))
        expected=max(.001,(last-first+.5)/float(fps))
        while time.monotonic()<cutoff:
            if a.audio.is_file() and a.audio.stat().st_size>=expected*48000*4:
                break
            time.sleep(.05)
        else:
            raise RuntimeError('Audio mix incomplete, provide --audio')
        check('FINISHED' in status and a.audio.is_file(),'Export failed, provide --audio')
    r.use_sequencer=False
    if hasattr(r,'use_compositing'):
        r.use_compositing=False
    trees=list(bpy.data.node_groups)+[getattr(s,'node_tree',None),getattr(s,'compositing_node_group',None)]
    check(not any(n.type=='OUTPUT_FILE' for t in trees if t for n in t.nodes), 'Isolate compositor output nodes before preview')
    r.film_transparent=False
    r.resolution_percentage=a.percent
    w,h=(v*a.percent//100 for v in (r.resolution_x,r.resolution_y))
    check(min(w,h)>0,'Preview size is too small')
    # Even H.264 dimensions, padding only the bottom or rightmost pixel if needed.
    w+=w%2
    h+=h%2
    r.image_settings.file_format='PNG'
    r.image_settings.color_mode='RGB'
    r.image_settings.color_depth='8'
    r.image_settings.compression=5
    r.use_file_extension=True
    s.frame_step=1
    if a.stage=='motion':
        r.engine='BLENDER_WORKBENCH'
        sh=s.display.shading
        sh.light='STUDIO'
        sh.color_type='SINGLE'
        sh.single_color=(.64,.64,.64)
        sh.show_cavity=True
        sh.cavity_type='WORLD'
        sh.show_specular_highlight=False
        sh.show_object_outline=False
        sh.show_shadows=False
        sh.show_xray=False
        s.display.render_aa='FXAA'
        if hasattr(r,'use_motion_blur'):
            r.use_motion_blur=False
    elif a.stage=='eevee':
        try:
            r.engine='BLENDER_EEVEE'
        except (TypeError,ValueError):
            r.engine='BLENDER_EEVEE_NEXT'
        if hasattr(s,'eevee') and hasattr(s.eevee,'taa_render_samples'):
            s.eevee.taa_render_samples=a.samples
    else:
        r.engine='CYCLES'
        if a.compute:
            pref=bpy.context.preferences.addons['cycles'].preferences
            pref.compute_device_type=a.compute
            devices=pref.get_devices_for_type(a.compute)
            check(any(d.type==a.compute for d in devices),'Requested compute device unavailable')
            for d in devices:
                d.use=(d.type==a.compute)
            s.cycles.device='GPU'
        s.cycles.samples=a.samples
        s.cycles.use_adaptive_sampling=False
        s.cycles.use_denoising=True
        s.cycles.use_animated_seed=False
        for vl in s.view_layers:
            vl.samples=0
        r.use_persistent_data=True
    frames=out/'frames'
    frames.mkdir()
    cuts=[]
    clock=time.monotonic()
    for i in range(start,end+1):
        s.frame_set(i)
        check((r.fps,r.fps_base,s.frame_start,s.frame_end)==preflight and s.camera,'Camera or timing changed')
        if not cuts or cuts[-1][1]!=s.camera.name:
            cuts.append([i,s.camera.name])
        frame=frames/f'{i:06d}.png'
        r.filepath=str(frame)
        check('FINISHED' in bpy.ops.render.render(write_still=True) and frame.is_file(),'Failed frame '+str(i))
        if i==start or (i-start+1)%30==0:
            print('preview',i-start+1,'/',count,'elapsed',round(time.monotonic()-clock,2),flush=True)
    render_time=time.monotonic()-clock
    path=out/('preview-'+a.stage+'.mp4')
    cmd=['ffmpeg','-nostdin','-v','error','-xerror','-n','-framerate',str(fps),'-start_number',str(start),'-start_number_range','1','-i',str(frames/'%06d.png')]
    if a.audio:
        offset=(start-first)/float(fps)
        dur=count/float(fps)
        cmd+=['-i',str(a.audio.resolve()),'-map','0:v:0','-map','1:a:0','-af',f'atrim=start={offset:.10f}:duration={dur:.10f},asetpts=PTS-STARTPTS','-c:a','aac','-b:a','192k']
    else:
        cmd+=['-an']
    cmd+=['-c:v','libx264','-crf','16','-preset','veryfast','-vf','pad=ceil(iw/2)*2:ceil(ih/2)*2:0:0,scale=out_color_matrix=bt709,format=yuv420p','-colorspace','bt709','-fps_mode','passthrough','-movflags','+faststart',str(path)]
    subprocess.run(cmd,check=True)
    data=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(path)]))['streams']
    v=next(x for x in data if x['codec_type']=='video')
    check(int(v['nb_read_frames'])==count and Fraction(v['avg_frame_rate'])==fps and (v['width'],v['height'])==(w,h),'Encoded timing or dimensions differ')
    check(abs(float(v['duration'])-count/float(fps))<.5/float(fps),'Encoded duration mismatch')
    if a.audio:
        check(any(x['codec_type']=='audio' for x in data),'Missing preview audio')
    report=dict(preview_only=True,stage=a.stage,engine=r.engine,frame_range=[start,end],frames=count,size=[w,h],fps=str(fps),seconds=count/float(fps),audio=bool(a.audio),camera_changes=cuts,render_seconds=round(render_time,3),total_seconds=round(time.monotonic()-clock,3))
    (out/'preview.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__':
    main()
