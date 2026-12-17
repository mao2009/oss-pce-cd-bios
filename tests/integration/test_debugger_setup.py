"""Real make/compiler and verified tiny archives test build-profile isolation."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
import setup as bootstrap


class DebuggerSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.cache=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'TOOLS_DIR':str(self.cache)});self.env.start();self.addCleanup(self.env.stop)
        revision='1'*40
        archive=self.cache/f'geargrafx-{revision}.tar.gz'
        files={'platforms/libretro/Makefile':b'INCLUDES = -I.\nOBJECTS = tiny.o\nCXXFLAGS += -DGG_DISABLE_DISASSEMBLER\nall: geargrafx_libretro.so\ngeargrafx_libretro.so: $(OBJECTS)\n\t$(CXX) -shared $(OBJECTS) -o $@\ntiny.o: tiny.cpp\n\t$(CXX) $(CXXFLAGS) -c $< -o $@\n',
               'platforms/libretro/tiny.cpp':b'#if defined(GG_DISABLE_DISASSEMBLER) || !defined(__LIBRETRO__)\n#error wrong_profile\n#endif\nint value() { return 1; }\n'}
        with tarfile.open(archive,'w:gz') as tar:
            for name,content in files.items():
                info=tarfile.TarInfo('project/'+name);info.size=len(content);tar.addfile(info,io.BytesIO(content))
        pin={'revision':revision,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'url':'unused'}
        self.pin=patch.dict(bootstrap.DEPENDENCIES,{'geargrafx':pin});self.pin.start();self.addCleanup(self.pin.stop)

    def test_normal_and_debugger_cache_are_independent(self):
        regular=bootstrap.fetch('geargrafx');debug=bootstrap.fetch('geargrafx',debugger=True)
        self.assertNotEqual(regular,debug)
        self.assertEqual((regular/'platforms/libretro/Makefile').read_bytes(),(debug/'platforms/libretro/Makefile').read_bytes())

    def test_debugger_configuration_really_compiles_without_disable_macro(self):
        debug=bootstrap.fetch('geargrafx',debugger=True)
        bootstrap.build_geargrafx(debug,1,debugger=True)
        self.assertTrue((debug/'platforms/libretro/geargrafx_libretro.so').is_file())
        # The generated probe links $(OBJECTS), not the .so: the manifest must bind them too.
        manifest=json.loads((debug/'.core-provenance.json').read_text())
        self.assertIn('platforms/libretro/tiny.o',manifest['artifacts'])
        self.assertIn('platforms/libretro/geargrafx_libretro.so',manifest['artifacts'])
        self.assertEqual(manifest['build']['mode'],'debugger')
        # The manifest resolved beside the linked object identifies the probe through it.
        from core_provenance import identify_core
        linked={'platforms/libretro/tiny.o':debug/'platforms/libretro/tiny.o'}
        prov=identify_core(core_path=debug/'platforms/libretro/geargrafx_libretro.so',
                           linked_artifacts=linked,dependencies=bootstrap.DEPENDENCIES,environ={})
        self.assertEqual((prov.validation_scope,prov.artifact_role),('FORMAL','generated-probe'))
        self.assertEqual(bootstrap.fetch('geargrafx',debugger=True),debug)

    def test_debugger_repeated_setup_reuses_objects(self):
        debug=bootstrap.fetch('geargrafx',debugger=True)
        bootstrap.build_geargrafx(debug,1,debugger=True)
        obj=debug/'platforms/libretro/tiny.o';mtime=obj.stat().st_mtime_ns
        bootstrap.build_geargrafx(bootstrap.fetch('geargrafx',debugger=True),1,debugger=True)
        self.assertEqual(obj.stat().st_mtime_ns,mtime)

    def test_pin_declaring_manifest_is_refused_for_non_pin_source_identity(self):
        # N1: the manifest revision must be bound to the verified source identity, not merely
        # to dependencies.json. A tree whose archive stamp is not the pinned archive cannot
        # receive a pin-declaring manifest (so a 1.8.10 tree can never be recorded as FORMAL).
        debug=bootstrap.fetch('geargrafx',debugger=True)
        (debug/'.verified-archive-sha256').write_text('f'*64+'\n')
        with self.assertRaisesRegex(ValueError,'not the pinned'):
            bootstrap.build_geargrafx(debug,1,debugger=True)
        self.assertFalse((debug/'.core-provenance.json').exists())

    def test_invalid_debugger_combination_fails_explicitly(self):
        for arguments in [('cc65','--debugger'),('geargrafx','--debugger','--desktop')]:
            result=subprocess.run([sys.executable,str(Path(bootstrap.__file__)),*arguments],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0);self.assertIn('--debugger',result.stderr)
