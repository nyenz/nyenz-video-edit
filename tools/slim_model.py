"""Store an ONNX model's numbers in 16 bits (half the file); they are made 32 bits again when the model is loaded, and all the
sums are still done in full precision:  python tools/slim_model.py in.onnx out.onnx   (needs: pip install onnx)"""
import sys

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def slim(src: str, dst: str) -> None:
    m = onnx.load(src)
    names = {x.name for x in m.graph.initializer}
    for x in [x for x in m.graph.input if x.name in names]:             # (weights listed as inputs keep an engine from preparing them)
        m.graph.input.remove(x)
    casts = []
    for t in m.graph.initializer:
        if t.data_type != TensorProto.FLOAT:
            continue
        a = numpy_helper.to_array(t)
        if a.size < 64 or np.abs(a).max() > 60000:
            continue
        name = t.name
        t.CopyFrom(numpy_helper.from_array(a.astype(np.float16), name + "_16"))
        casts.append(helper.make_node("Cast", [name + "_16"], [name], to=TensorProto.FLOAT))
    for n in reversed(casts):
        m.graph.node.insert(0, n)
    if m.ir_version < 4:
        m.ir_version = 4
    onnx.save(m, dst)


if __name__ == "__main__":
    slim(sys.argv[1], sys.argv[2])
