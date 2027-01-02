# Classes That Can Form Cycles

> For every class, whether one of its instances can be part of a reference cycle. Reference counts free anything else
> by themselves, so a collector of cycles for `--no-gc` would leave those classes alone. Today the answer is only
> reported; no emitted code depends on it.

`src/analysis/class_cycles.cpp` answers from the resolved interfaces, which hold the field types of every class the
build knows, those of libraries included. `natpy --verbose` prints one line for each class of the modules it compiles, and the
totals:

```
[natpy] class cycles: shapes.Tree: cyclic (left: Tree)
[natpy] class cycles: shapes.Scene: acyclic in this program only (root: Base, open to subclasses)
[natpy] class cycles: shapes.Leaf: acyclic
[natpy] class cycles: 3 class(es): 2 acyclic, ...
```

A reason is a shortest path of fields that leads from the class back to itself, or to something that may hold any object.

## 1. What a verdict means

It is about objects whose class is **exactly** the one named. An object of a subclass has the verdict of its subclass, and a
variable typed with the class says nothing of the object in it. So a collector would ask the object, through its
class's `TypeInfo`, and never the static type.

- **Acyclic**: no chain of references from such an object leads back to it, whatever the program does. It can still be
  held by a cycle.
- **Cyclic**: it might. Anything the analysis does not know counts as cyclic.
- **As its type arguments**: a generic class that holds cycles only through them. `Box[int]` is acyclic, and `Box[Node]` is
  cyclic when a `Node` holds one. Each instantiation is a class of its own.

## 2. What an object holds

The nodes of the graph are classes with their type arguments, and the edges go from a class to what its instances hold
directly: the fields of the class and its bases, or the items of a container.

| A slot of type | May hold |
|---|---|
| `int`, `float`, `bool`, `str`, `bytes`, `bytearray`, `range`, an enum, `type[C]` | nothing that holds anything |
| a `cython.*` scalar or pointer | nothing: a raw pointer owns no reference; a `cython.libcpp` container holds its arguments |
| `list`, `dict`, `set`, `frozenset`, `tuple` | its item types |
| `object`, a `Callable`, a generator | anything: a closure or a frame holds what it captured |
| a `Protocol`, a generic interface | anything: classes satisfy it without naming it, and the compiler makes views |
| a `@value_type` or a `@final` class | that class |
| any other class, or an interface | that class and its subclasses (§3) |
| a type parameter | its argument |

`T | None` holds what `T` does. A class is cyclic by itself when a base has no interface (the exceptions the runtime
defines, which hold their cause and context) or when it has an `__emit_cpp__` block that declares more than scalars and raw pointers
([store-effects.md §2](store-effects.md)), the stdlib's own included, except for the containers above. Class variables and
module variables are no part of an object.

## 3. Subclasses, and modules compiled later

A field of a class that is not `@final` may hold an object of any subclass, one that refers back included:

```python
# library
class Part: ...
class Owner:
    part: Part            # acyclic as far as the library can see

# program, compiled later
class Back(Part):
    owner: Owner          # Owner -> Back -> Owner
```

So there are two verdicts:

- **In a program**, every module is known, and a slot holds the subclasses found in them. This one may be trusted only by what
  is built with the whole program: the executable.
- **In any program**, a slot of a class that may be subclassed holds anything. It rests only on `@final` classes, value types and
  builtins, so it stays true whatever is compiled later, and code in a library may rely on it.

A consumer gets both for the classes of a library too. What they need (field types, bases, `@final`, the text of
`__emit_cpp__`) is in the `.ntpi` already, so nothing is stored for them and the format stays as it is.
A collector would add one fact at run time: a library's compiled code follows the second verdict, and the
program's start-up could mark the classes that only the first one clears in their `TypeInfo`, before any object exists.
A shared library that several programs load must not be marked: its `TypeInfo` has to hold for all of them.

## Testing

`tests/unit/class_cycles_test.cpp` covers each row of §2, subclasses in both worlds, interfaces, and generic
classes with their subclasses.

## See also

- [memory-model.md](../01-type-system/memory-model.md) — the two backends, and why `--no-gc` leaks cycles.
- [runtime-type-info.md](../01-type-system/runtime-type-info.md) — `TypeInfo`.
