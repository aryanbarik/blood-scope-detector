import os
import unittest

import numpy as np

from blood_scope_detector import geometry


class RasterTest(unittest.TestCase):
    def test_closed_edges_and_winding(self):
        # Right triangle with corners (1,1), (3,1), (1,3). (2,2)
        # touches only its diagonal, (0,0) only a vertex, (3,2) misses.
        tri = np.array([[[.25, .25], [.75, .25], [.25, .75]]])
        expected = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13]
        for vertices in (tri, tri[:, ::-1]):
            np.testing.assert_array_equal(geometry._rasterize(vertices, 4, 4), expected)

    def test_subtexel_intersection_on_nonsquare_atlas(self):
        # No texel center falls inside this sliver. It crosses a row boundary.
        tri = np.array([[[.201, .24], [.205, .26], [.209, .24]]])
        np.testing.assert_array_equal(geometry._rasterize(tri, 10, 4), [2, 12])

    def test_empty_is_not_clean(self):
        with self.assertRaises(ValueError):
            geometry._rasterize(np.empty((0, 3, 2)), 512, 512)

    def test_unrecognized_model_rejected(self):
        with self.assertRaisesRegex(ValueError, 'revalidate'):
            geometry._checked('dx90.vtx', b'changed strip data')


@unittest.skipUnless(os.environ.get('TF2_DIR'), 'requires the retail tf directory')
class RetailProjectionTest(unittest.TestCase):
    def test_asymmetric_quadrants_project_only_onto_glass(self):
        """Orthographic depth-tested probes through the complete stock mesh.

        Paint the two selected UV islands with a four-colour atlas (0 = clear).
        Sample that atlas on the *first visible face*, independently of face IDs,
        casting rays at both ends in model-space XY. The insert is deliberately
        off-center: the two lenses differ in size and handedness, so a symmetric
        bullseye would miss registration errors. No game images are stored.
        """
        tf = os.environ['TF2_DIR']
        size = 2048
        colors = np.zeros((size, size), np.uint8)
        x, y = geometry.lens_texels(tf, size, size)
        colors[y, x] = 1 + ((x + .5) / size >= .482).astype(int) + 2 * ((y + .5) / size >= .070)
        vertices, faces = geometry._mesh(tf)
        a, b, c = vertices[faces].astype(np.float64).transpose(1, 0, 2)
        ab, ac = b - a, c - a
        cross = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
        cross[cross == 0] = np.nan  # parallel to ray: no projected area
        # Expected colours (rear, front). Last three probes hit the rear rim,
        # front rim, and raised hinged cap respectively.
        for px, py, expected in [(-.6, 10.1, (2, 1)), (.6, 10.1, (1, 2)),
                                 (-.6, 8.9, (4, 3)), (.6, 8.9, (3, 4)),
                                 (-.4, 9.85, (2, 4)), (1.5, 9.6, (0, 4)),
                                 (2.2, 9.6, (0, 0)), (0, 14.6, (0, 0))]:
            ax, ay = px - a[:, 0], py - a[:, 1]
            s = (ax * ac[:, 1] - ay * ac[:, 0]) / cross
            t = (ab[:, 0] * ay - ab[:, 1] * ax) / cross
            hits = np.flatnonzero((s >= 0) & (t >= 0) & (s + t <= 1))
            depth = a[hits, 2] + s[hits] * ab[hits, 2] + t[hits] * ac[hits, 2]
            near = hits[[depth.argmin(), depth.argmax()]]
            uv = a[near, 6:] + s[near, None] * ab[near, 6:] + t[near, None] * ac[near, 6:]
            col, row = (uv * size).astype(int).T
            with self.subTest(x=px, y=py):
                np.testing.assert_array_equal(colors[row, col], expected)
