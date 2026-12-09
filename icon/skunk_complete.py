"""Standalone animated skunk. Dependencies: numpy, matplotlib, pillow."""
import numpy as np
from matplotlib.patches import Circle
from matplotlib.animation import FuncAnimation, PillowWriter

ENABLE_PUFF = True
FPS = 30
OUTPUT = 'skunk_complete.gif'

import matplotlib.pyplot as plt
from matplotlib.patches import Polygon
from pathlib import Path

# Coordinates in the reference image's 1240 x 1240 coordinate system.
D='#20262e'; B='#1b2128'; M='#292f38'; W='#f0f0f2'; T='#009e91'; L='#fdfdfd'
fig, ax = plt.subplots(figsize=(8,8))
fig.subplots_adjust(0,0,1,1)
ax.set(xlim=(0,1240), ylim=(1240,0), aspect='equal'); ax.axis('off')
def poly(c,*p):
    ax.add_patch(Polygon(p,closed=True,facecolor=c,edgecolor=c,linewidth=.35))
def line(*p,c=L,w=2.5):
    x,y=zip(*p); ax.plot(x,y,color=c,lw=w,solid_capstyle='round',solid_joinstyle='round')
# Tail silhouette and facets
poly(D,(32,442),(162,204),(306,103),(555,84),(695,180),(778,326),(700,548),(465,725),(314,887),(255,811),(241,731),(320,590),(215,462))
poly(B,(306,103),(555,84),(600,185))
poly(W,(306,103),(600,185),(535,395),(478,280))
poly(W,(600,185),(704,387),(535,395))
poly(W,(187,280),(478,280),(288,374),(32,442))
poly(B,(32,442),(288,374),(215,462))
poly(B,(288,374),(478,280),(454,589))
poly(B,(478,280),(535,395),(454,589))
poly(W,(535,395),(704,387),(454,589))
poly(W,(704,387),(503,680),(370,747),(314,887),(299,713),(454,589))
poly(B,(241,731),(299,713),(314,887),(255,811))
for p in [[(32,442),(187,280),(306,103),(478,280),(187,280),(288,374),(215,462)],[(288,374),(454,589),(478,280)],[(555,87),(600,185),(535,395),(704,387),(778,326)],[(704,387),(454,589),(299,713),(320,590)],[(241,731),(307,813)],[(299,713),(314,887),(465,725)],[(454,589),(370,747)]]: line(*p)
# Far legs
poly(B,(435,1039),(600,1015),(512,1083),(527,1119),(568,1135),(579,1168),(465,1168),(449,1136))
poly(M,(449,1136),(512,1083),(527,1119),(568,1135),(579,1168),(465,1168))
poly(B,(780,975),(882,921),(843,1118),(890,1134),(907,1168),(813,1168),(754,1060))
poly('#007f78',(780,975),(882,921),(843,1118))
# Main body silhouette
poly(D,(314,887),(370,827),(465,725),(540,704),(617,699),(766,730),(879,619),(1020,595),(1090,614),(1119,650),(1138,731),(1160,761),(1201,791),(1190,815),(1133,829),(960,835),(882,921),(745,1071),(752,1129),(777,1143),(788,1168),(700,1168),(660,1044),(544,992),(313,1104),(322,1128),(350,1150),(359,1168),(232,1168),(237,1131),(294,1013))
poly(B,(314,887),(465,725),(540,704),(649,736),(475,772),(370,827))
poly(W,(314,887),(475,772),(649,736),(748,764),(766,730),(959,620),(1076,649),(1046,612),(1090,614),(1072,635),(1160,781),(1134,826),(1080,716),(1003,698),(982,665),(928,653),(897,713),(943,758),(851,798),(784,813),(529,842),(416,881),(294,1013))
poly(T,(766,730),(879,619),(959,620))
poly(B,(897,713),(928,653),(982,665),(1003,698),(945,699),(943,758))
poly(M,(943,758),(1003,698),(1080,716),(1160,781),(1134,826),(1090,823))
poly(B,(943,758),(1090,823),(1134,826),(960,835),(791,886),(851,798))
poly(W,(1067,757),(1085,742),(1101,770))
poly('#00a99a',(1160,781),(1201,791),(1171,798))
poly('#00776f',(1171,798),(1201,791),(1190,815),(1178,819))
poly(B,(294,1013),(416,881),(529,842),(313,1104),(258,1168),(232,1168))
poly(D,(529,842),(544,992),(313,1104))
poly(B,(529,842),(694,938),(544,992))
poly(T,(544,992),(694,938),(660,1044))
poly(M,(694,938),(791,886),(960,835),(882,921),(745,1071))
poly(B,(694,938),(745,1071),(752,1129),(777,1143),(788,1168),(700,1168),(660,1044))
for p in [[(314,887),(475,772),(649,831)],[(540,704),(649,736)],[(475,772),(416,881)],[(258,1168),(313,1104),(529,842),(694,938),(791,886),(960,835)],[(313,1104),(544,992)],[(694,938),(660,1044)],[(694,938),(745,1071),(882,921)],[(745,1071),(752,1129)],[(791,886),(897,713)],[(943,758),(945,699),(1003,698)],[(1134,826),(1160,781)]]: line(*p)
line((529,842),(544,992),(694,938),c='#36d5c9')

N = 48
# Store original geometry; all shared vertices undergo the same deformation.
patches = [(p, p.get_xy().copy()) for p in ax.patches]
lines = [(l, np.column_stack(l.get_data()).copy()) for l in ax.lines]

def smooth(x):
    x = np.clip(x, 0, 1)
    return x*x*(3-2*x)

def rotate(points, pivot, angle):
    d = points - pivot
    c, s = np.cos(angle), np.sin(angle)
    return pivot + np.column_stack((c*d[:,0]-s*d[:,1], s*d[:,0]+c*d[:,1]))

def deform(points, phase):
    x,y = points.T
    # Tail sways around its root; the neck blends into the fixed torso.
    tail = smooth((850-y)/380) * smooth((850-x)/100)
    head = smooth((x-790)/170) * smooth((940-y)/100)
    p = rotate(points, np.array([325,850]), tail * 0.075*np.sin(phase))
    p = rotate(p, np.array([850,800]), head * 0.065*np.sin(phase+0.9))
    return p

def move(frame):
    phase = 2*np.pi*frame/N
    for p, original in patches:
        p.set_xy(deform(original,phase))
    for l, original in lines:
        l.set_data(*deform(original,phase).T)
    return [p for p,_ in patches]+[l for l,_ in lines]


cloud = [Circle((0,0), 1, color='#00aa83', alpha=0, zorder=-1) for _ in range(7)]
for p in cloud: ax.add_patch(p)

def update(frame):
    artists = move(frame)
    if not ENABLE_PUFF:
        for p in cloud:
            p.set_alpha(0)
        return artists + cloud
    t = (frame/N - .18) % 1
    for i,p in enumerate(cloud):
        u = (t-i*.045)/.58
        v = np.clip(u,0,1)
        p.center = (300-340*v, 875-100*v+22*np.sin(i*2.4))
        p.radius = 12+45*v+8*(i%3)
        p.set_alpha(float(.52*np.sin(np.pi*v)**.8) if 0<u<1 else 0)
    return artists+cloud


if __name__ == '__main__':
    fig.set_size_inches(4, 4)
    fig.patch.set_facecolor('white')
    ax.set_xlim(-130, 1285)
    ax.set_ylim(1240, -175)

    output_dir = Path(__file__).parent

    # Export static PNG
    fig.savefig(
        output_dir / 'skunk.png',
        dpi=300,
        transparent=True,
        bbox_inches='tight',
        pad_inches=0.05
    )

    # Export animated GIF
    ani = FuncAnimation(
        fig, update,
        frames=N,
        interval=1000/FPS,
        blit=True
    )

    ani.save(
        output_dir / OUTPUT,
        writer=PillowWriter(fps=FPS),
        dpi=200
    )

    plt.close(fig)
