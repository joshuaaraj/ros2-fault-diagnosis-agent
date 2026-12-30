"""What a scenario changes in the pipeline, as its file's `injection` says."""
from pathlib import Path
from typing import NamedTuple, Optional

EXTRA_NODES = Path(__file__).parents[1] / 'nodes'
FAULTY_EXECUTABLES = Path(__file__).parents[1] / 'faulty'


class Injection(NamedTuple):
    ros_arguments: dict = {}  # by executable, for the launch file's `<executable>_args`
    rename: dict = {}  # executable -> the name that its node gets instead
    extra_node: Optional[str] = None  # a script in EXTRA_NODES, of a node with the same name
    kill: Optional[str] = None  # a process, once all nodes are up
    # A source file in FAULTY_EXECUTABLES, without its extension: <executable>/<fault>.
    faulty_executable: Optional[str] = None
    # In the pipeline's container. The fault begins when it appears, not at the launch.
    wait_for_file: Optional[str] = None

    def launch_arguments(self):
        given = {executable: [text] for executable, text in self.ros_arguments.items()}
        for executable, name in self.rename.items():
            given.setdefault(executable, []).append(f'-r __node:={name}')
        return [f'{executable}_args:={" ".join(texts)}' for executable, texts in given.items()]

    def nodes(self, healthy):
        """Return the nodes that come up, given those of the healthy pipeline."""
        renamed = {f'/{old}': f'/{new}' for old, new in self.rename.items()}
        return {renamed.get(node, node) for node in healthy} | self._extra('/')

    def processes(self, healthy):
        """Return the processes that must run to the end. Each has its executable's name."""
        return ({node.lstrip('/') for node in healthy} | self._extra()) - {self.kill}

    def _extra(self, prefix=''):
        return {prefix + self.extra_node} if self.extra_node else set()
