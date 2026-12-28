"""Regenerate example/timeline.png, the figure shown in README.md.

The PNG is a static export of the `_timeline.html` that

    wardhop -i example/demo_stays.xlsx -o example/output/case

writes, so the README never drifts from what the tool actually produces.
Static export needs `kaleido` and a Chrome binary; neither is a dependency of
wardhop itself, which only ever writes HTML.

    pip install kaleido && python example/render_png.py
"""

from pathlib import Path

from wardhop import find_contacts, load_stays, stay_timeline

HERE = Path(__file__).resolve().parent

stays = load_stays(HERE / "demo_stays.xlsx")
figure = stay_timeline(stays, find_contacts(stays))
figure.write_image(HERE / "timeline.png", width=1400, height=620, scale=2)
print(f"wrote {HERE / 'timeline.png'}")
