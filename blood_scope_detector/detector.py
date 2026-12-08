"""Classify the fraction of glass texels visibly covered by wear blood."""
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np


@dataclass(frozen=True, slots=True)
class Coverage:
    covered_texels: int
    lens_texels: int
    category: str

    @property
    def coverage_percent(self) -> float:
        return 100 * self.covered_texels / self.lens_texels

    def record(self) -> dict:
        return {'category': self.category, 'coverage_percent': self.coverage_percent,
                'covered_texels': self.covered_texels, 'lens_texels': self.lens_texels}


def classify(opacity: np.ndarray, almost_full: Decimal = Decimal(90), full: Decimal = Decimal(99)) -> Coverage:
    """Input is the effective wear-blood opacity at the selected glass texels only."""
    if not almost_full.is_finite() or not full.is_finite() or not 0 < almost_full < full <= 100:
        raise ValueError('thresholds must satisfy 0 < almost-full < full <= 100 percent')
    if not opacity.size or not np.isfinite(opacity).all() or opacity.min() < 0 or opacity.max() > 1:
        raise ValueError('empty or invalid blood opacity on lens')
    covered = int(np.count_nonzero(opacity >= 0.5))
    total = opacity.size
    f_num, f_den = full.as_integer_ratio()
    a_num, a_den = almost_full.as_integer_ratio()
    category = (
        'full' if covered * 100 * f_den >= total * f_num
        else 'almost-full' if covered * 100 * a_den >= total * a_num
        else 'partial' if covered
        else 'clean'
    )
    return Coverage(covered, total, category)


def detect(
    tf_dir: Path,
    paint: int,
    wear: str,
    team: str,
    seed: int,
    almost_full: Decimal = Decimal(90),
    full: Decimal = Decimal(99),
) -> Coverage:
    from .compositor import Textures, render_blood
    from .geometry import lens_texels
    from .recipes import Recipes

    recipes = Recipes(tf_dir)
    graph = recipes.resolve(paint, wear, team)
    x, y = lens_texels(tf_dir, graph.width, graph.height)
    return classify(render_blood(graph, Textures(recipes), seed, x, y), almost_full, full)
