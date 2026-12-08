#!/usr/bin/env python3
"""Writes NetLink_ALL_Images.zip, the image DB of the NetLink plugin, into the folder given (default: build).

    57001.png   icon of the "Internet" row in ConnectedDrive: a globe outline in the stock list-icon style
                (nbte.lineicon); imageIdModel 92 in NetLink.xml

Every imageId used in NetLink.xml must exist here.
"""
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "vendor"))     # the nbte package (vendor/nbte -> sdk/nbte)
from nbte import lineicon  # noqa: E402

ENTRY_ICON = 57001
SWAP_RB = True               # the HMI plugin image path shows red and blue exchanged (see Weather/res/make_db.py)


def main(argv):
    out = argv[0] if argv else os.path.join(HERE, "..", "build")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "NetLink_ALL_Images.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("%d.png" % ENTRY_ICON, lineicon.icon_png("globe", swap_rb=SWAP_RB))
    print("wrote %s" % path)


if __name__ == "__main__":
    main(sys.argv[1:])
