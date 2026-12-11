# Draw a static, faceted skunk and export it as a transparent multi-size icon.
# The Agg backend allows rendering on machines without a graphical display.
import matplotlib
# Call matplotlib.use to perform this step.
matplotlib.use("Agg")
# Import matplotlib.pyplot for use in this module.
import matplotlib.pyplot as plt
# Import Polygon for use in this module.
from matplotlib.patches import Polygon
# Import Path for use in this module.
from pathlib import Path

# Coordinates in the reference image's 1240 x 1240 coordinate system.
D='#20262e'; B='#1b2128'; M='#292f38'; W='#f0f0f2'; T='#009e91'; L='#fdfdfd'
# Update (fig, ax) for the current operation.
fig, ax = plt.subplots(figsize=(8,8))
# Call fig.subplots_adjust to perform this step.
fig.subplots_adjust(0,0,1,1)
# Call ax.set to perform this step.
ax.set(xlim=(0,1240), ylim=(1240,0), aspect='equal'); ax.axis('off')
# Small drawing helpers keep the coordinate-based artwork below readable.
def poly(c,*p):
    # Call ax.add_patch to perform this step.
    ax.add_patch(Polygon(p,closed=True,facecolor=c,edgecolor=c,linewidth=.35))
def line(*p,c=L,w=2.5):
    # Update (x, y) for the current operation.
    x,y=zip(*p); ax.plot(x,y,color=c,lw=w,solid_capstyle='round',solid_joinstyle='round')
# Tail silhouette and facets
poly(D,(32,442),(162,204),(306,103),(555,84),(695,180),(778,326),(700,548),(465,725),(314,887),(255,811),(241,731),(320,590),(215,462))
# Add a colored facet to the artwork.
poly(B,(306,103),(555,84),(600,185))
# Add a colored facet to the artwork.
poly(W,(306,103),(600,185),(535,395),(478,280))
# Add a colored facet to the artwork.
poly(W,(600,185),(704,387),(535,395))
# Add a colored facet to the artwork.
poly(W,(187,280),(478,280),(288,374),(32,442))
# Add a colored facet to the artwork.
poly(B,(32,442),(288,374),(215,462))
# Add a colored facet to the artwork.
poly(B,(288,374),(478,280),(454,589))
# Add a colored facet to the artwork.
poly(B,(478,280),(535,395),(454,589))
# Add a colored facet to the artwork.
poly(W,(535,395),(704,387),(454,589))
# Add a colored facet to the artwork.
poly(W,(704,387),(503,680),(370,747),(314,887),(299,713),(454,589))
# Add a colored facet to the artwork.
poly(B,(241,731),(299,713),(314,887),(255,811))
# Process each p in turn.
for p in [[(32,442),(187,280),(306,103),(478,280),(187,280),(288,374),(215,462)],[(288,374),(454,589),(478,280)],[(555,87),(600,185),(535,395),(704,387),(778,326)],[(704,387),(454,589),(299,713),(320,590)],[(241,731),(307,813)],[(299,713),(314,887),(465,725)],[(454,589),(370,747)]]: line(*p)
# Draw distant limbs before the main body so later shapes overlap them.
# Far legs
poly(B,(435,1039),(600,1015),(512,1083),(527,1119),(568,1135),(579,1168),(465,1168),(449,1136))
# Add a colored facet to the artwork.
poly(M,(449,1136),(512,1083),(527,1119),(568,1135),(579,1168),(465,1168))
# Add a colored facet to the artwork.
poly(B,(780,975),(882,921),(843,1118),(890,1134),(907,1168),(813,1168),(754,1060))
# Add a colored facet to the artwork.
poly('#007f78',(780,975),(882,921),(843,1118))
# Layer the silhouette, colored facets, and outlines in painting order.
# Main body silhouette
poly(D,(314,887),(370,827),(465,725),(540,704),(617,699),(766,730),(879,619),(1020,595),(1090,614),(1119,650),(1138,731),(1160,761),(1201,791),(1190,815),(1133,829),(960,835),(882,921),(745,1071),(752,1129),(777,1143),(788,1168),(700,1168),(660,1044),(544,992),(313,1104),(322,1128),(350,1150),(359,1168),(232,1168),(237,1131),(294,1013))
# Add a colored facet to the artwork.
poly(B,(314,887),(465,725),(540,704),(649,736),(475,772),(370,827))
# Add a colored facet to the artwork.
poly(W,(314,887),(475,772),(649,736),(748,764),(766,730),(959,620),(1076,649),(1046,612),(1090,614),(1072,635),(1160,781),(1134,826),(1080,716),(1003,698),(982,665),(928,653),(897,713),(943,758),(851,798),(784,813),(529,842),(416,881),(294,1013))
# Add a colored facet to the artwork.
poly(T,(766,730),(879,619),(959,620))
# Add a colored facet to the artwork.
poly(B,(897,713),(928,653),(982,665),(1003,698),(945,699),(943,758))
# Add a colored facet to the artwork.
poly(M,(943,758),(1003,698),(1080,716),(1160,781),(1134,826),(1090,823))
# Add a colored facet to the artwork.
poly(B,(943,758),(1090,823),(1134,826),(960,835),(791,886),(851,798))
# Add a colored facet to the artwork.
poly(W,(1067,757),(1085,742),(1101,770))
# Add a colored facet to the artwork.
poly('#00a99a',(1160,781),(1201,791),(1171,798))
# Add a colored facet to the artwork.
poly('#00776f',(1171,798),(1201,791),(1190,815),(1178,819))
# Add a colored facet to the artwork.
poly(B,(294,1013),(416,881),(529,842),(313,1104),(258,1168),(232,1168))
# Add a colored facet to the artwork.
poly(D,(529,842),(544,992),(313,1104))
# Add a colored facet to the artwork.
poly(B,(529,842),(694,938),(544,992))
# Add a colored facet to the artwork.
poly(T,(544,992),(694,938),(660,1044))
# Add a colored facet to the artwork.
poly(M,(694,938),(791,886),(960,835),(882,921),(745,1071))
# Add a colored facet to the artwork.
poly(B,(694,938),(745,1071),(752,1129),(777,1143),(788,1168),(700,1168),(660,1044))
# Process each p in turn.
for p in [[(314,887),(475,772),(649,831)],[(540,704),(649,736)],[(475,772),(416,881)],[(258,1168),(313,1104),(529,842),(694,938),(791,886),(960,835)],[(313,1104),(544,992)],[(694,938),(660,1044)],[(694,938),(745,1071),(882,921)],[(745,1071),(752,1129)],[(791,886),(897,713)],[(943,758),(945,699),(1003,698)],[(1134,826),(1160,781)]]: line(*p)
# Draw an outline or detail on the artwork.
line((529,842),(544,992),(694,938),c='#36d5c9')
# Generate transparent browser icons at standard sizes.
if __name__ == '__main__':
    # Import Image for use in this module.
    from PIL import Image
    # Import BytesIO for use in this module.
    from io import BytesIO
    # Update out for the current operation.
    out = Path(__file__).resolve().parent
    # Update buf for the current operation.
    buf = BytesIO()
    # Call fig.savefig to perform this step.
    fig.savefig(buf, format='png', dpi=64, transparent=True)
    # Call buf.seek to perform this step.
    buf.seek(0)
    # Update im for the current operation.
    im = Image.open(buf).convert('RGBA')
    # Call im.save to perform this step.
    im.save(out / 'favicon.ico', sizes=[(16,16),(32,32),(48,48),(64,64)])
    # Call plt.close to perform this step.
    plt.close(fig)
