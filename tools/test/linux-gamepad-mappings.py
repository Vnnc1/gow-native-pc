"""Compile production SDL export/GLFW fallback with observing input fixtures.

Requires Qt Core and Clang; no controller, display or game data.
Checks GUID conversion and mapping selection, not physical button/axis behavior.
"""
import argparse
import importlib.util
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser(description=__doc__)
for name in ('runtime', 'compiler', 'output'):
    p.add_argument('--' + name, required=True, type=Path)
a = p.parse_args()
a.output = a.output.resolve()
a.output.mkdir(parents=True, exist_ok=True)
spec = importlib.util.spec_from_file_location('extract', Path(__file__).with_name('render-delivery-tests.py'))
extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract)
runtime = (a.runtime / 'src/lib/gow_integracion.cpp').read_text(encoding='utf-8')
signature = 'if (const char *raw = std::getenv("GOW_GAMEPAD_MAPPINGS")'
start = runtime.index(signature)
guard_start = runtime.rfind('#if ', 0, start)
guard = runtime[guard_start:runtime.index('\n', guard_start)]
body = guard + '\n' + extract.extract(runtime, signature) + '\n#endif\n'
launcher = (ROOT / 'launcher/src/lanzador.cpp').read_text(encoding='utf-8')
start = launcher.index('    QByteArray mappings;', launcher.index('bool Lanzador::iniciar('))
export = launcher[start:launcher.index('#endif', start)]

runtime_cpp = r"""
#include <array>
#include <cstdio>
#include <cstdlib>
#include <sstream>
#include <string>
#include <vector>
struct Pad { const char *guid = nullptr; bool mapped = false; };
std::array<Pad, 16> pads;
std::vector<std::string> calls;
const char *guidA = "03000000373500004010000000010000";
const char *guidB = "03000000513100002d50000011010000";
extern "C" const char *glfwGetJoystickGUID(int i) { return pads.at(i).guid; }
extern "C" int glfwJoystickIsGamepad(int i) { return pads.at(i).mapped; }
int SetGamepadMappings(const char *map) {
    calls.emplace_back(map);
    for (auto &pad : pads)
        if (pad.guid && calls.back().starts_with(std::string(pad.guid) + ",")) pad.mapped = true;
    return 1;
}
void apply() {
""" + body + r"""
}
void require(bool ok) { if (!ok) { std::fputs("FAIL\n", stderr); std::exit(1); } }
int main(int argc, char **argv) {
    require(argc == 2);
    std::string test = argv[1];
    std::string mapA = std::string(guidA) + ",Fallback,a:b0,";
    std::string mapB = std::string(guidB) + ",Known,a:b1,";
    std::string maps = mapA + "\n" + mapB + "\n";
    setenv("GOW_GAMEPAD_MAPPINGS", maps.c_str(), 1);
    pads[0] = {guidA, false};
    if (test == "known") pads[0].mapped = true;
    else if (test == "mixed") pads[1] = {guidB, true};
    else if (test == "shared-guid") pads[15] = {guidA, true};
    else if (test == "disconnected") pads = {};
    else if (test == "absent") unsetenv("GOW_GAMEPAD_MAPPINGS");
    else if (test == "empty") setenv("GOW_GAMEPAD_MAPPINGS", "", 1);
    else if (test == "mismatched-guid") setenv("GOW_GAMEPAD_MAPPINGS", mapB.c_str(), 1);
    else if (test == "duplicate") {
        maps = mapA + "\n" + std::string(guidA) + ",Replacement,a:b1,";
        setenv("GOW_GAMEPAD_MAPPINGS", maps.c_str(), 1);
    } else require(test == "unknown" || test == "android");
    apply();
    if (test == "android") require(calls.empty() && !pads[0].mapped);
    else if (test == "unknown" || test == "mixed" || test == "duplicate") {
        require(calls.size() == 1 && calls[0] == mapA && pads[0].mapped);
        apply(); require(calls.size() == 1);
    } else require(calls.empty());
    std::printf("PASS: %s\n", argv[1]);
}
"""
(a.output / 'runtime.cpp').write_text(runtime_cpp, encoding='utf-8')
# Define after system includes to exercise only the production platform guard.
(a.output / 'android.cpp').write_text(runtime_cpp.replace('void apply() {',
    '#define __ANDROID__ 1\nvoid apply() {'), encoding='utf-8')
(a.output / 'launcher.cpp').write_text(r"""
#include <QByteArray>
#include <QProcessEnvironment>
#include <QString>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
std::vector<const char *> devices;
int allocated = 0, freed = 0;
int SDL_NumJoysticks() { return static_cast<int>(devices.size()); }
char *SDL_GameControllerMappingForDeviceIndex(int i) {
    const char *map = devices.at(i);
    if (!map) return nullptr;
    auto *copy = static_cast<char *>(std::malloc(std::strlen(map) + 1));
    std::strcpy(copy, map); ++allocated; return copy;
}
void SDL_free(void *map) { ++freed; std::free(map); }
QProcessEnvironment exported() {
    QProcessEnvironment entorno;
""" + export + r"""
    return entorno;
}
void require(bool ok) { if (!ok) { std::fputs("FAIL\n", stderr); std::exit(1); } }
int main(int argc, char **argv) {
    require(argc == 2);
    if (std::string(argv[1]) == "export") {
        devices = {nullptr,
            "03008665373500004010000000010000,Pad A,a:b0,crc:6586,",
            "03001234513100002d50000011010000,Pad B,b:b1,"};
        QString expected = QStringLiteral(
            "03000000373500004010000000010000,Pad A,a:b0,crc:6586,\n"
            "03000000513100002d50000011010000,Pad B,b:b1,\n");
        require(exported().value(QStringLiteral("GOW_GAMEPAD_MAPPINGS")) == expected);
        require(allocated == 2 && freed == 2);
    } else {
        require(std::string(argv[1]) == "none"); devices = {nullptr};
        require(!exported().contains(QStringLiteral("GOW_GAMEPAD_MAPPINGS")));
        require(!allocated && !freed);
    }
    std::printf("PASS: launcher %s\n", argv[1]);
}
""", encoding='utf-8')

(a.output / 'CMakeLists.txt').write_text("""
cmake_minimum_required(VERSION 3.21)
project(GamepadMappingTests LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
find_package(Qt6 6.5 REQUIRED COMPONENTS Core)
add_compile_options(-Wall -Wextra -fsanitize=address,undefined -fno-omit-frame-pointer)
add_link_options(-fsanitize=address,undefined)
add_executable(gamepad-runtime runtime.cpp)
add_executable(gamepad-android android.cpp)
add_executable(gamepad-launcher launcher.cpp)
target_link_libraries(gamepad-launcher PRIVATE Qt6::Core)
""", encoding='utf-8')
build = a.output / 'build'
subprocess.run(['cmake', '-S', str(a.output), '-B', str(build), '-G', 'Ninja',
                '-DCMAKE_CXX_COMPILER=' + str(a.compiler.absolute())], check=True, timeout=120)
subprocess.run(['cmake', '--build', str(build), '--parallel', '2'], check=True, timeout=120)
for case in ('unknown', 'known', 'mixed', 'shared-guid', 'disconnected', 'absent', 'empty', 'mismatched-guid', 'duplicate'):
    subprocess.run([str(build / 'gamepad-runtime'), case], check=True, timeout=20)
subprocess.run([str(build / 'gamepad-android'), 'android'], check=True, timeout=20)
for case in ('export', 'none'):
    subprocess.run([str(build / 'gamepad-launcher'), case], check=True, timeout=20)
