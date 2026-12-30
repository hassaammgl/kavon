import pytest

from mylang.errors import CompileError
from mylang.lexer import tokenize
from mylang.parser import parse
from mylang.typechecker import check


def check_source(source: str):
    return check(parse(tokenize(source)))


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # io.print, strings, and casts
        (
            "import io;\nclass C { int x; }\nint main() { C c = C(1); io.print(c); return 0; }\n",
            "line 3: cannot print value of type C",
        ),
        (
            "import io;\nint main() {\n    int[] a = [1];\n    io.print(a);\n    return 0;\n}\n",
            "line 4: cannot print value of type int[]",
        ),
        (
            "import io;\nint main() { io.print([1, 2]); return 0; }\n",
            "line 2: array literal is only allowed when initializing an array",
        ),
        (
            "import io;\nint main() { int x = io.print(1); return x; }\n",
            "line 2: cannot initialize 'x' of type int with value of type void",
        ),
        (
            'int main() { string s = "a" + "b"; return 0; }\n',
            "line 1: operator '+' is not defined for type string",
        ),
        (
            'int main() { bool b = "a" < "b"; return 0; }\n',
            "line 1: operator '<' is not defined for type string",
        ),
        (
            'int main() { return int("5"); }\n',
            "line 1: cannot cast value of type string to int",
        ),
        (
            "int main() { string s = string(5); return 0; }\n",
            "line 1: cannot cast a value to string",
        ),
        (
            "class C { int x; }\nint main() { C c = C(1); return int(c); }\n",
            "line 2: cannot cast value of type C to int",
        ),
        (
            "int main() {\n    int[] a = [1];\n    return int(a);\n}\n",
            "line 3: cannot cast value of type int[] to int",
        ),
        # imports and namespace resolution
        (
            "int main() { io.print(1); return 0; }\n",
            "line 1: unknown variable 'io'",
        ),
        (
            "int main() { float x = sqrt(9.0); return 0; }\n",
            "line 1: bad call to 'sqrt'",
        ),
        (
            "import math;\nint main() { float x = sqrt(9.0); return 0; }\n",
            "line 2: bad call to 'sqrt'",
        ),
        (
            "import math;\nint main() { float x = math.PI; return 0; }\n",
            "line 2: cannot initialize 'x' of type float with value of type float_64",
        ),
        (
            "import math;\nint main() { return math.PI; }\n",
            "line 2: return type mismatch: expected int, found float_64",
        ),
        (
            "import math;\nint main() { int math = 1; return 0; }\n",
            "line 2: 'math' is an imported library name",
        ),
        (
            "import math;\nint math() { return 1; }\nint main() { return 0; }\n",
            "line 2: 'math' is an imported library name",
        ),
        (
            "import math;\nint f(int math) { return math; }\nint main() { return 0; }\n",
            "line 2: 'math' is an imported library name",
        ),
        # namespaced built-in functions
        (
            "import math;\nint main() { return math.abs(); }\n",
            "line 2: bad call to 'math.abs'",
        ),
        (
            "import math;\nint main() { return int(math.abs(true)); }\n",
            "line 2: 'math.abs' requires a numeric argument, found bool",
        ),
        (
            "import math;\nint main() { bool b = math.min(int_64(1), 1.0) == 1; return 0; }\n",
            "line 2: 'math.min' requires arguments of the same numeric type, found int_64 and float",
        ),
        (
            "import math;\nint main() { bool b = math.min(true, false); return 0; }\n",
            "line 2: 'math.min' is not defined for type bool",
        ),
        (
            "import math;\nint main() { float x = math.sqrt(4); return 0; }\n",
            "line 2: 'math.sqrt' requires a float or float_64 argument, found int",
        ),
        (
            "import math;\nint main() { float x = math.pow(2.0, float_64(3.0)); return 0; }\n",
            "line 2: 'math.pow' requires arguments of the same float type, found float and float_64",
        ),
        (
            "import math;\nint main() { float x = math.pow(2, 3); return 0; }\n",
            "line 2: 'math.pow' requires float or float_64 arguments, found int",
        ),
        (
            "import math;\nint main() { float x = math.floor(4); return 0; }\n",
            "line 2: 'math.floor' requires a float or float_64 argument, found int",
        ),
        (
            "import math;\nint main() { return math.nope(1.0); }\n",
            "line 2: library 'math' has no function 'nope'",
        ),
        (
            "import math;\nint main() { float x = math.PI(); return 0; }\n",
            "line 2: 'math.PI' is a constant, not a function",
        ),
        (
            "import math;\nint main() { return math.abs; }\n",
            "line 2: 'math.abs' is a function; call it with '()'",
        ),
        (
            "import math;\nconst int X = math.abs(-5);\nint main() { return X; }\n",
            "line 2: function calls are not allowed in compile-time constants",
        ),
        (
            "import io;\nint main() { int x = io.input_int(1); return 0; }\n",
            "line 2: bad call to 'io.input_int'",
        ),
        (
            "import string;\nint main() { int n = string.length(5); return 0; }\n",
            "line 2: argument 1 of 'string.length' must be string, found int",
        ),
        (
            "import string;\nint main() { string s = string.concat(\"a\", 1); return 0; }\n",
            "line 2: argument 2 of 'string.concat' must be string, found int",
        ),
        (
            "import string;\nint main() { string s = string.charAt(\"abc\", 1.0); return 0; }\n",
            "line 2: argument 2 of 'string.charAt' must be int, found float",
        ),
        (
            "import string;\nint main() { string s = string.substring(\"abc\", 0); return 0; }\n",
            "line 2: bad call to 'string.substring'",
        ),
        (
            "import string;\nint main() { bool b = string.isEmpty(1); return 0; }\n",
            "line 2: argument 1 of 'string.isEmpty' must be string, found int",
        ),
        (
            "import string;\nint main() { string s = string.missing(\"a\"); return 0; }\n",
            "line 2: library 'string' has no function 'missing'",
        ),
        # break, continue, for, and compound assignment
        (
            "int main() {\n    break;\n    return 0;\n}\n",
            "line 2: 'break' outside a loop",
        ),
        (
            "int main() {\n    continue;\n    return 0;\n}\n",
            "line 2: 'continue' outside a loop",
        ),
        (
            "int main() {\n    while (true) {\n        break;\n        return 1;\n    }\n    return 0;\n}\n",
            "line 4: unreachable code",
        ),
        (
            "int main() {\n    while (true) {\n        continue;\n        return 1;\n    }\n    return 0;\n}\n",
            "line 4: unreachable code",
        ),
        (
            "int main() {\n    for (rw int i = 0; i < 3; i++) {\n    }\n    return i;\n}\n",
            "line 4: unknown variable 'i'",
        ),
        (
            "int main() {\n    for (rw int i = 0; i; i++) {\n    }\n    return 0;\n}\n",
            "line 2: 'for' condition must be of type bool, found int",
        ),
        (
            "int main() {\n    for (int i = 0; i < 3; i++) {\n    }\n    return 0;\n}\n",
            "line 2: cannot change 'i', declare it with 'rw'",
        ),
        (
            "int main() {\n    rw bool b = false;\n    b++;\n    return 0;\n}\n",
            "line 3: operator '++' is not defined for type bool",
        ),
        (
            "int main() {\n    const int N = 1;\n    N++;\n    return N;\n}\n",
            "line 3: cannot change 'N', it is a compile-time constant",
        ),
        (
            "int main() {\n    int x = 1;\n    x++;\n    return x;\n}\n",
            "line 3: cannot change 'x', declare it with 'rw'",
        ),
        (
            "int main() {\n    rw bool b = true;\n    b += 1;\n    return 0;\n}\n",
            "line 3: operator '+=' is not defined for type bool",
        ),
        (
            "int main() {\n    rw float f = 1.0;\n    f %= 2.0;\n    return 0;\n}\n",
            "line 3: operator '%=' is not defined for type float",
        ),
        (
            "int main() {\n    rw float f = 1.0;\n    f += 2;\n    return 0;\n}\n",
            "line 3: operator '+=' requires a value of type float, found int",
        ),
        (
            "int main() {\n    int x = 1;\n    x += 2;\n    return x;\n}\n",
            "line 3: cannot change 'x', declare it with 'rw'",
        ),
        (
            "int main() {\n    for (rw int i = 0; i < 3; i++) {\n        return 1;\n    }\n}\n",
            "line 1: 'main' can end without return",
        ),
        (
            "int main() { missing(); return 0; }\n",
            "line 1: bad call to 'missing'",
        ),
        # classes and methods
        (
            "class Empty {\n}\nint main() { return 0; }\n",
            "line 1: class 'Empty' must declare at least one field",
        ),
        (
            "class C { int x; }\nclass C { int y; }\nint main() { return 0; }\n",
            "line 2: class 'C' defined twice",
        ),
        (
            "class C {\n    int x;\n    int x;\n}\nint main() { return 0; }\n",
            "line 3: 'x' already declared",
        ),
        (
            "class C {\n    int x;\n    int x() { return 1; }\n}\nint main() { return 0; }\n",
            "line 3: 'x' already declared",
        ),
        (
            "class C {\n    int x;\n    int get() { return x; }\n    int get() { return 0; }\n}\nint main() { return 0; }\n",
            "line 4: 'get' already declared",
        ),
        (
            "class C { int x; }\nint C() { return 1; }\nint main() { return 0; }\n",
            "line 2: 'C' is already used as a class name",
        ),
        (
            "int C() { return 1; }\nclass C { int x; }\nint main() { return 0; }\n",
            "line 2: 'C' is already used as a function name",
        ),
        (
            "class C {\n    int x;\n    int get() {\n    }\n}\nint main() { return 0; }\n",
            "line 3: 'C.get' can end without return",
        ),
        (
            "class C {\n    int x;\n    int get(int x) {\n        return x;\n    }\n}\nint main() { return 0; }\n",
            "line 3: 'x' already declared",
        ),
        (
            "class C { rw int x; }\nint main() {\n    C c = C(1);\n    c.x = 2;\n    return 0;\n}\n",
            "line 4: cannot change field 'x' of 'c', declare it with 'rw'",
        ),
        (
            "class C { int x; }\nint main() {\n    rw C c = C(1);\n    c.x = 2;\n    return 0;\n}\n",
            "line 4: field 'x' of class 'C' is read-only; declare it with 'rw'",
        ),
        (
            "class C { int x; }\nint main() {\n    C c = C(1);\n    return c.y;\n}\n",
            "line 4: class 'C' has no field 'y'",
        ),
        (
            "class C { int x; }\nint main() {\n    C c = C(1);\n    c.missing();\n    return 0;\n}\n",
            "line 4: class 'C' has no method 'missing'",
        ),
        (
            "class C { int x; int get() { return x; } }\nint main() {\n    C c = C(1);\n    return c.get;\n}\n",
            "line 4: 'get' is a method of class 'C'; call it with '()'",
        ),
        (
            "class C { int x; }\nint main() {\n    C c = C(1);\n    c.x();\n    return 0;\n}\n",
            "line 4: 'x' is a field of class 'C', not a method",
        ),
        (
            "class C { int x; int get() { return x; } }\nint main() {\n    rw C c = C(1);\n    c.get = 2;\n    return 0;\n}\n",
            "line 4: 'get' is a method of class 'C', not a field",
        ),
        (
            "class C {\n    rw int x;\n    rw int inc() { x += 1; return x; }\n}\nint main() {\n    C c = C(1);\n    c.inc();\n    return 0;\n}\n",
            "line 7: cannot call mutating method 'inc' on read-only 'c', declare it with 'rw'",
        ),
        (
            "class C {\n    rw int x;\n    int bad() { x += 1; return x; }\n}\nint main() { return 0; }\n",
            "line 3: cannot change field 'x' in read-only method 'bad'; declare the method with 'rw'",
        ),
        (
            "class C {\n    int x;\n    rw int bad() { x += 1; return x; }\n}\nint main() { return 0; }\n",
            "line 3: field 'x' is read-only; declare it with 'rw'",
        ),
        (
            "class C {\n    rw int x;\n    rw int inc() { x += 1; return x; }\n    int bad() { return inc(); }\n}\nint main() { return 0; }\n",
            "line 4: cannot call mutating method 'inc' inside read-only method 'bad'; declare the method with 'rw'",
        ),
        (
            "class C { int x; }\nint main() { C c = C(); return 0; }\n",
            "line 2: bad call to 'C'",
        ),
        (
            "class C { int x; }\nint main() { C c = C(1.0); return 0; }\n",
            "line 2: argument 1 of 'C' expects int, found float",
        ),
        (
            "int main() { Foo f = Foo(1); return 0; }\n",
            "line 1: unknown type 'Foo'",
        ),
        (
            "class C { int x; }\nint main() { C c = C(1); if (c) { return 1; } return 0; }\n",
            "line 2: 'if' condition must be of type bool, found C",
        ),
        (
            "class A { int x; }\nclass B { int x; }\nint main() {\n    rw A a = A(1);\n    B b = B(2);\n    a = b;\n    return 0;\n}\n",
            "line 6: cannot assign value of type B to 'a' of type A",
        ),
        (
            "int main() {\n    int x = 1;\n    return x.y;\n}\n",
            "line 3: type int has no fields",
        ),
        # arrays
        (
            "int main() {\n    int[] a = [];\n    return 0;\n}\n",
            "line 2: array literal must contain at least one element",
        ),
        (
            "int main() {\n    int[] a = [1, 2.0, 3];\n    return 0;\n}\n",
            "line 2: array element 2 must have type int, found float",
        ),
        (
            "int main() {\n    int[] a = [1, 2];\n    int_64 i = 0;\n    return a[i];\n}\n",
            "line 4: array index must be of type int, found int_64",
        ),
        (
            "int main() {\n    int[] a = [1, 2];\n    a[0] = 5;\n    return 0;\n}\n",
            "line 3: cannot change 'a', declare it with 'rw'",
        ),
        (
            "int main() {\n    rw int[] a = [1, 2];\n    a.length = 5;\n    return 0;\n}\n",
            "line 3: cannot change 'length' of 'a', it is read-only",
        ),
        (
            "int main() {\n    int[] a = [1, 2];\n    return a.size;\n}\n",
            "line 3: arrays only have the 'length' member",
        ),
        (
            "int main() {\n    int x = 1;\n    return x[0];\n}\n",
            "line 3: 'x' is not an array",
        ),
        (
            "int main() {\n    int[] a = [1, 2];\n    a.length();\n    return 0;\n}\n",
            "line 3: type int[] has no methods",
        ),
        (
            "int main() {\n    rw int[] a = [1, 2];\n    a[0] = 1.5;\n    return 0;\n}\n",
            "line 3: cannot assign value of type float to an array element of type int",
        ),
        (
            "int main() {\n    rw int[] a = [1, 2];\n    a = [1, 2, 3];\n    return 0;\n}\n",
            "line 3: array literal has 3 elements, expected 2",
        ),
        (
            "int main() {\n    int x = [1, 2];\n    return x;\n}\n",
            "line 2: array literal is only allowed when initializing an array",
        ),
        (
            "int main() {\n    int[] a = 5;\n    return 0;\n}\n",
            "line 2: cannot initialize 'a' of type int[] with value of type int",
        ),
    ],
)
def test_rejects_invalid_basic_feature_programs(source, expected):
    with pytest.raises(CompileError) as info:
        check_source(source)

    assert str(info.value) == expected
