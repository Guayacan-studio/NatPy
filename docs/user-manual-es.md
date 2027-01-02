# Manual de usuario de NatPy

NatPy compila módulos de **Python con tipado estático** a C++ y luego a un
ejecutable nativo. Usa el analizador sintáctico de CPython 3.14, así que si
conoce Python 3.14 ya conoce la sintaxis; esta página cubre solo lo que es
distinto.

Versión en inglés: [user-manual.md](user-manual.md).

## 1. Instalación

Descomprima el archivo de la versión y agregue su directorio `bin/` al `PATH`.
(También puede instalar el compilador con `uv` en el entorno
virtual de su proyecto; vea §4.) NatPy también necesita un compilador de C++20,
porque le entrega el C++ generado:

| Sistema | Compilador |
|---|---|
| macOS | Herramientas de línea de comandos de Xcode (`xcode-select --install`) |
| Windows | `clang++` de LLVM-mingw en el `PATH`; o Visual Studio Build Tools desde un Developer Command Prompt, y entonces agregue `--windows-toolchain msvc` |
| Linux | Clang 19 o posterior con `ld.lld` (`apt install clang lld`; en Ubuntu 24.04 `apt install clang-19 lld-19`, con `/usr/lib/llvm-19/bin` en el `PATH`), con glibc 2.39 o posterior |

Compruebe la instalación con `natpy --version`.

## 2. Hola, NatPy

```python
# src/hello.py
def greet(name: str) -> str:
    return f"hello {name}"

def __main__() -> int:          # el programa empieza aquí; el valor devuelto es el código de salida
    print(greet("world"))
    return 0
```

```bash
natpy -O3 -flto -I src --main hello -o hello src/hello.py
./hello
```

No existe `if __name__ == "__main__":`; NatPy llama a `__main__()` por usted.

> **¿Por qué `-O3 -flto`?** La biblioteca estándar se distribuye precompilada
> por sabor de optimización, y las versiones publicadas incluyen ese. Si
> `natpy` responde `stdlib flavor 'o0' not found ... (available: o3-lto)`,
> pase las opciones del sabor que indica.

## 3. Comandos de uso diario

| Si quiere | Ejecute |
|---|---|
| Solo comprobar tipos (rápido, no escribe nada) | `natpy --check -I src src` |
| Ver el C++ generado | `natpy -c --out-dir gen -I src src` |
| Construir un ejecutable | `natpy -O3 -flto -I src --main app -o app src` |
| Información de depuración / conteo de referencias en lugar de GC | agregue `-g` / `--no-gc` |
| Errores legibles por máquinas | agregue `--error-format json` |
| Ver cada comando que ejecuta natpy | agregue `-v` |

`-I src` indica que los nombres de módulo empiezan en `src`; el `src` final
indica *compilar todo lo que contiene*. **Solo se compilan los módulos que se
pasan como entradas**, aunque otro módulo los importe. `--main` es necesario
cuando se compila más de un módulo. Los archivos generados van a `./natpy-out`
(se cambia con `--out-dir`).

Todas las opciones están en [cli.md](04-compiler-internals/cli.md).

## 4. Proyectos (`pyproject.toml`)

Cuando la línea de comandos crezca, describa la compilación en el
`pyproject.toml` de la raíz de su proyecto y ejecute `natpy` sin argumentos. Un
proyecto mínimo:

```toml
# pyproject.toml
[project]
name = "hello"
version = "0.1.0"

[tool.natpy]
main = "hello"        # el módulo de entrada
target = "host"       # compilar para esta máquina
optimize = 3
lto = true
```

```bash
natpy                 # construye build/natpy/default/hello a partir de src/
natpy --check         # el mismo proyecto, solo comprobación de tipos
```

`natpy` busca un `pyproject.toml` desde el directorio actual hacia arriba, y el
primero que encuentra debe tener una tabla `[tool.natpy]` para contar. Las
claves son las opciones de la línea de comandos escritas como configuración
(`optimize` es `-O`, `lto` es `-flto`, `defines` es `-D`, ...), y una opción que
usted escriba en la línea de comandos prevalece sobre el archivo.

**Una receta por plataforma de destino.** Agregue una tabla
`[tool.natpy.variants.<nombre>]` por cada destino (compilador, opciones, entorno
del SDK) y elija una por su nombre:

```toml
[tool.natpy.variants.arm-linux]
target = "linux-arm64"
cxx = "${TOOLS}/clang++"   # ${NOMBRE} lee una variable de entorno
ar = "${TOOLS}/llvm-ar"                            # ${NOMBRE:-valor} le da un valor por omisión
```

```bash
natpy --list-variants           # qué puede construir el proyecto
natpy --variant arm-linux   # construir esa receta
```

**Reutilizar una receta de destino.** Lo que es cierto de un destino sin importar
el programa (compilador, entorno del SDK, definiciones, opciones) se puede
escribir una sola vez como *receta* y nombrar desde cada variante que compila para
ese destino, o tomar de una biblioteca que la publica: la biblioteca estándar
publica una por plataforma (`windows-gnu`, `macos`, `linux`, `ios-arm64`,
`ios-simulator-arm64`, `android-arm64-v8a`, `android-x86_64`, `web`). Las recetas y la biblioteca estándar de las consolas no se
publican: véase la sección 11.3 de [project-config.md](04-compiler-internals/project-config.md).

```toml
[tool.natpy.recipes.arm-linux]                # propia
target = "linux-arm64"
cxx = "${TOOLS}/clang++"

[tool.natpy.variants.game-linux]
recipe = "arm-linux"
main = "game.main"

[tool.natpy.variants.game-android]
recipe = "natpy-stdlib:android-arm64-v8a"
emit = "shared"

[tool.natpy.variants.game-ios]
recipe = "natpy-stdlib:ios-arm64"             # la de la biblioteca estándar: el SDK, el destino y las opciones
main = "game.main"
optimize = 3
```

Una receta dice cómo compilar para un destino, nunca qué compilar ni cómo
optimizar: el programa (`main`, `sources`, ...) y el sabor (`optimize`, `lto`,
...) quedan en su variante, que además puede reemplazar cualquier valor de la
receta. Una receta publicada se lee del entorno virtual, así que ejecute `uv
sync` antes (`uv sync --group natpy` para las de la biblioteca estándar), y toma
la ubicación del SDK de una variable de entorno que usted define: `IOS_SDK` e
`IOS_SIMULATOR_SDK` para las de iOS (las rutas por omisión de Xcode si no están
definidas), y `NDK_BIN` para las de Android (el directorio `bin` del Clang del NDK). Puede nombrar las recetas de `natpy-stdlib` y las de las bibliotecas
que liste en `dependencies`; `natpy -v` muestra qué recetas usó la compilación y
de dónde las leyó. Una biblioteca publica las suyas con tablas
`[tool.natpy.recipes.<nombre>]` y `natpy --emit umbrella-wheel`. Todas las recetas
de un proyecto de biblioteca se publican, así que una local que nombra un
directorio del proyecto (`include-dirs = ["third_party/inc"]`) necesita
`publish = false` para seguir siendo privada; las recetas de un proyecto de
aplicación son siempre locales (véanse las
secciones 4.9 y 12 de
[project-config.md](04-compiler-internals/project-config.md)).

**Bibliotecas y compilador desde un registro.** Las bibliotecas de NatPy se
instalan con [`uv`](https://docs.astral.sh/uv/): anótelas en `dependencies`,
elija con un extra los destinos para los que compila y fije el compilador en un
grupo de dependencias:

```toml
[project]
dependencies = ["mylib>=1.2"]

[project.optional-dependencies]
ps5 = ["mylib[ps5]", "natpy-stdlib[ps5]"]    # lo que instala `uv sync --extra ps5`

[dependency-groups]
natpy = ["natpy-compiler==1.25.0"]           # el compilador (un wheel por plataforma)

[tool.uv]
package = false

[[tool.uv.index]]                            # el compilador y la stdlib
name = "natpy"
url = "https://pypi.guayacan.studio/simple/"

[[tool.uv.index]]                            # solo para bibliotecas de un registro propio
name = "myregistry"
url = "https://forgejo.example.org/api/packages/my-org/pypi/simple"

[tool.uv.sources]
natpy-compiler = { index = "natpy" }
natpy-stdlib = { index = "natpy" }
mylib = { index = "myregistry" }
```

```bash
uv sync --group natpy --extra ps5     # compilador, bibliotecas y stdlib para ps5 en .venv
uv run --no-sync natpy --variant ps5  # natpy encuentra .venv por sí mismo; no hace falta --lib
```

`mylib[ps5]` instala todos los sabores de `mylib` para PS5. Para instalar un solo
sabor, agregue el sabor al extra: `mylib[ps5-os]` descarga únicamente el payload
`os` de `mylib`, de las bibliotecas de las que depende y de la stdlib (todas
deben publicar `os` para `ps5`; de lo contrario `natpy` se detiene con un
mensaje que indica los sabores que sí publican). Una biblioteca puede reunir varios
sabores de un destino en un mismo payload; en ese caso
también se instalan los demás que contiene. Un proyecto que declara
`ps5-os` entre sus extras recibe `--extra ps5-os` de `--list-variants` para una
variante compilada con `os`.

`natpy --check-lock` revisa el lock sin compilar nada: el compilador,
`natpy-stdlib` y los wheels de la stdlib por destino que figuran en `uv.lock`
deben estar todos en la versión del `natpy` que ejecuta (código de salida 0 si
lo están; 1, con las entradas incorrectas y sus líneas, si no):

```bash
uv run --no-sync natpy --check-lock   # lee ./uv.lock; --lock <ruta> indica otro
```

### Documentación que acompaña a una biblioteca

Una biblioteca puede distribuir su documentación y otros archivos junto con ella:
`docs` y `assets` en su `[tool.natpy]` (patrones como `"docs/**/*.md"`; su `readme`
se incluye siempre) van en sus wheels, y `uv sync` los instala en su entorno como
`.venv/lib/natpy/docs/<biblioteca>/` y `.venv/lib/natpy/assets/<biblioteca>/`. El
manual y la especificación de NatPy se instalan del mismo modo, en
`.venv/lib/natpy/docs/natpy/`. Para ver qué hay:

```bash
uv run --no-sync natpy --list-docs        # docs y assets de cada biblioteca, un archivo por línea
uv run --no-sync natpy --list-docs-json   # lo mismo en JSON, para scripts y agentes
```

Las claves se describen en
[project-config.md §4.10](04-compiler-internals/project-config.md#410-docs-and-assets).

Un registro privado lee sus credenciales de `UV_INDEX_MYREGISTRY_USERNAME` y
`UV_INDEX_MYREGISTRY_PASSWORD`. No marque el índice con `explicit = true`: entonces
no se encontrarían los wheels por destino que `mylib[ps5]` arrastra. Un punto de
partida comentado es
[`pyproject.toml.example`](../pyproject.toml.example); toda la configuración está
en [project-config.md](04-compiler-internals/project-config.md), y cómo viajan
las bibliotecas como wheels está en
[wheel-distribution.md](04-compiler-internals/wheel-distribution.md).

## 5. En qué se diferencia de Python normal

**1. El nivel superior del módulo contiene solo declaraciones:** imports, `def`,
`class`, `nombre: Tipo = valor` y `type X = ...`. Nada de sentencias sueltas ni
globales sin tipo. Los imports y las clases van a nivel de módulo, nunca dentro
de una función.

```python
LIMIT: int = 5          # correcto
print("hi")             # error: statement of kind 'Expr' is not allowed at module top level
```

**2. Anote el tipo de cada parámetro y de cada retorno.** Las variables locales
se infieren, y una variable conserva su tipo (`x = 1` y luego `x = "a"` es un
error).

```python
def add(x: int, y: int = 10) -> int:
    return x + y
```

**3. Declare los campos en el cuerpo de la clase.** Asignar `self.x` sin
declararlo es un error.

```python
class Box:
    v: int                       # obligatorio
    def __init__(self, v: int) -> None:
        self.v = v
```

**4. `None` requiere `T | None`.** Redúzcalo antes de usarlo con
`if x is not None:` o `assert x is not None`. Usar un valor sin reducir
(atributo, llamada a método, subíndice, `for`, `len()`, aritmética) es un error
de compilación.

```python
def find(items: list[Box], v: int) -> Box | None:
    for b in items:
        if b.v == v:
            return b
    return None
```

**5. `A | B` solo se permite en tipos de parámetros** (es una abreviatura de
sobrecargas), no en retornos, campos ni variables. Allí use una clase base
común o un `Protocol`, u `object` acotado con `isinstance()`; `T | None` siempre
es válido.

**6. `int` es un entero de 64 bits.** No hay enteros de precisión arbitraria.

**7. Una variable local debe estar asignada en todos los caminos antes de
leerla** (`possibly unbound` es un error de compilación). `return`, `break` y
`continue` dentro de `finally` también son errores.

**8. Las clausuras copian lo que capturan.** No modifique después una variable
capturada, y una función anidada no puede llamarse a sí misma.

**9. Para datos pequeños e inmutables, use `@value_type`.** Es una estructura
simple, sin asignación en el montón. Importar `natpy` es específico de NatPy;
para ejecutar el archivo con CPython ponga `runtime/python` de una copia del
código fuente de NatPy en `PYTHONPATH`.

```python
from dataclasses import dataclass
from natpy import value_type

@dataclass(frozen=True)
@value_type
class Point:
    x: float
    y: float
```

**10. `_` en un destino de desempaquetado o de `for` es un comodín**
(`a, _ = pair`, `for _, _ in rows`) en una función que nunca lee `_`: puede
repetirse y tener cualquier tipo. Si la función lee `_`, es una variable
normal, como en Python.

**11. `dict` y `set` no iteran en orden de inserción.** `for k in d`,
`d.items()`, `list(s)` y `json.dumps(d)` siguen el orden de la tabla hash, que no
está especificado y cambia entre ejecuciones y compilaciones. Si el orden llega a
la salida, a un archivo o a una prueba, use `sorted(d)`, una `list` o
`collections.OrderedDict`.

## 6. Qué se puede usar

f-strings, `*args`/`**kwargs`, clases y herencia, `@dataclass`, enumeraciones,
genéricos (`class Box[T]`), generadores, comprensiones, excepciones (incluidas
sus propias clases), `match` / `case`, `Final` e hilos realmente paralelos (`threading`, sin GIL).

`match` admite todos los patrones de Python. El compilador conoce el tipo del sujeto, así que un patrón que nunca puede
coincidir es un error, y una función cuyos casos cubren todos los miembros de una enumeración no necesita un `return`
después de ellos:

```python
def area(s: Shape) -> float:
    match s:
        case Circle(r):
            return 3.14159 * r * r
        case Rect(w, h) if w == h:
            return w * w
        case Rect(w, h):
            return w * h
        case _:
            return 0.0
```

Termine un `match` que deba cubrir todos los valores con `case _: assert_never(x)` (`from typing import assert_never`): no
compila mientras quede alguno. Un patrón de `list` o de `dict` necesita un sujeto con ese tipo, así que compruebe antes un
`object` con `isinstance(x, list[int])`.

`async` / `await` funcionan como en Python, con las tareas, grupos, tiempos límite, colas y cerrojos de `asyncio`
([async.md](03-semantics/async.md)). Un `gather` con resultados de tipos distintos da una tupla.

Hay disponible un subconjunto de la biblioteca estándar: `abc`, `argparse`,
`array`, `asyncio`, `atexit`, `collections`, `copy`, `csv`, `dataclasses`, `datetime`,
`enum`, `functools`, `gc`, `html`, `io`, `itertools`, `json`, `logging`, `math`,
`os`, `pathlib`, `pickle`, `platform`, `random`, `re`, `signal`, `stat`,
`string`, `struct`, `sys`, `threading`, `time`, `types`, `typing`, `unittest`,
`uuid`, `zipfile`, `zlib`. No se pueden importar paquetes de Python de terceros;
sí se pueden importar bibliotecas de NatPy ya compiladas (§4).

## 7. Qué no funciona (todavía)

- `input()` y el `open()` incorporado son errores de compilación: escriba `from io import open` para
  archivos de texto (el habitual `open(ruta, "r", encoding=...)`, usable en un `with`),
  `io.open_binary(ruta, "rb")` para los binarios, o `pathlib.Path.open()`.
- `asyncio` no tiene sockets, flujos, subprocesos ni señales, y no hay `except*` ni expresiones generadoras asíncronas
  ([async.md](03-semantics/async.md)).
- `typing.NamedTuple`, `typing.TypedDict` y `collections.namedtuple` (use un
  `@dataclass` congelado o una `tuple[...]` simple).
- `enum.Flag` / `enum.IntFlag`, y miembros de enumeración que guarden objetos o
  tuplas (use un `IntEnum` con miembros `RW = R | W` y un `dict` indexado por el
  miembro).
- Los imports deben formar un árbol: un ciclo es un error de compilación. Mueva
  el código compartido a un tercer módulo.
- Python dinámico: `eval`, monkey-patching, cambios de clase en ejecución.

## 8. Códigos de salida

| `natpy` termina con | Significado |
|---|---|
| `0` | Éxito |
| `1` | Su código tiene un error (el mensaje señala la línea), o una biblioteca de NatPy que su proyecto necesita no está instalada para el destino (`uv sync`) |
| `2` | Línea de comandos incorrecta, o un error en `pyproject.toml` (también: falta `--main`, o no hay `__main__`) |
| `3` | El compilador de C++ falló con código generado: es un fallo de NatPy, repórtelo |
| `4` | Error interno del compilador: repórtelo |

El código de salida de su programa es lo que devuelve `__main__()`.

## 9. Cómo leer los errores

```
bad.py:1:6: error: parameter 'x' has no type annotation; ... [resolve]
```

Es decir, `archivo:línea:columna: severidad: mensaje [etapa]`. Los más comunes
(los mensajes de NatPy están en inglés):

| El mensaje contiene | Solución |
|---|---|
| `has no type annotation` | anote el parámetro |
| `declares no field 'x'` | agregue `x: T` al cuerpo de la clase |
| `possibly-None value` | redúzcalo antes (`if x is not None:` / `assert`) |
| `is not supported` | la construcción aún no existe en NatPy |
| `cannot assign None to a value of type` | escriba `T \| None` |
| `incompatible type` | el tipo del valor no es el declarado |
| `a union type is only allowed in a parameter annotation` | úselo solo en parámetros; en otro lugar, una clase base u `object` + `isinstance` |
| `possibly unbound` | asigne la variable local en todos los caminos |
| `not allowed at module top level` | muévalo a `__main__()` o anótelo |
| `unknown module` | pase el módulo (o su directorio) como entrada |
| `import cycle detected` | rompa el ciclo |
| `missing required argument` / `too many positional arguments` | corrija la llamada |

## 10. Compare su programa con CPython

Un programa de NatPy es Python válido, así que CPython sirve de referencia
gratuita:

```bash
cd src && python3 -c "import hello, sys; sys.exit(hello.__main__())"
```

La salida debe coincidir con la del programa compilado.

## 11. Para ir más lejos

- Compilar para otras plataformas (consolas, ARM64, Android): variantes en `pyproject.toml` (§4) y el [README](../README.md#building-for-other-targets-consoles-arm64-android-).
- Compartir bibliotecas compiladas (`.natpylib`): [library-bundles.md](04-compiler-internals/library-bundles.md) y, como wheels, [wheel-distribution.md](04-compiler-internals/wheel-distribution.md).
- La especificación completa: [docs/README.md](README.md).
