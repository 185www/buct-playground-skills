"""MINIMAL SYNTHETIC EXAMPLE — not scientific data or a contest answer."""
import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    fig = plt.figure(figsize=(60 / 25.4, 45 / 25.4), layout="constrained")
    grid = fig.add_gridspec(2, 1, height_ratios=[3, 1])
    ax = fig.add_subplot(grid[0])
    x = np.linspace(0, 2 * np.pi, 100)
    ax.plot(x, np.sin(x), linewidth=0.4, label="signal")
    ax.fill_between(x, np.sin(x) - 0.15, np.sin(x) + 0.15, alpha=0.25)
    ax.set_title(r"Synthetic $x^2$, $\alpha$", fontsize=8)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=6)
    raster = fig.add_subplot(grid[1])
    bitmap = np.arange(16 * 16 * 3, dtype=np.uint8).reshape(16, 16, 3)
    raster.imshow(bitmap, interpolation="nearest", aspect="auto")
    raster.set_title("16 × 16 px source", fontsize=6)
    raster.set_xticks([])
    raster.set_yticks([])
    return fig
