import os
import unittest

import bpy

from grille_cdae.common import *
from grille_cdae.blender.object_properties import ObjectProperties, ObjectRole

import grille_cdae.addon as addon


BLEND = os.path.join(os.path.dirname(__file__), "data", "v0_10.blend")  # made by data/make_v0_10.py with the 0.10 addon


def setUpModule(): addon.register()
def tearDownModule(): addon.unregister()


def _clear():
    for o in list(bpy.data.objects): bpy.data.objects.remove(o)
    for m in list(bpy.data.meshes): bpy.data.meshes.remove(m)



class V010ObjectTest(unittest.TestCase):

    def setUp(self):
        _clear()
        with bpy.data.libraries.load(BLEND, link=False) as (src, dst):
            dst.objects = [name for name in src.objects if name in ("billboard", "autobillboard")]


    def tearDown(self):
        _clear()


    def test_reads_0_10_billboard_properties(self):
        bb = bpy.data.objects["billboard"]
        self.assertEqual(ObjectProperties.role[bb], ObjectRole.Billboard)
        self.assertEqual(ObjectProperties.lod_size[bb], 32)
        self.assertIs(ObjectProperties.bb_flag0[bb], True)

        auto = bpy.data.objects["autobillboard"]
        self.assertEqual(ObjectProperties.role[auto], ObjectRole.AutoBillboard)
        self.assertEqual(ObjectProperties.lod_size[auto], 128)
        self.assertEqual(ObjectProperties.bb_dimension[auto], 256)
        self.assertEqual(ObjectProperties.bb_equator_steps[auto], 8)


    def test_defaults_match_0_10(self):
        obj = bpy.data.objects.new("new", None)
        try:
            self.assertIs(ObjectProperties.bb_flag0[obj], False)
            self.assertEqual(ObjectProperties.bb_dimension[obj], 64)
            self.assertEqual(ObjectProperties.bb_equator_steps[obj], 16)
        finally:
            bpy.data.objects.remove(obj)
