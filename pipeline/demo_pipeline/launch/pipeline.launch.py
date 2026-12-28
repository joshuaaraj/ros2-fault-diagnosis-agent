"""Start the demo pipeline, one process per node.

Each node has a `<node>_args` option holding ordinary ROS arguments for that node,
such as `-p name:=value` or `-r from:=to`.
"""
import shlex

from ament_index_python.packages import get_package_share_path
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
import xacro

NODES = [
    ('demo_pipeline', 'camera_driver'),
    ('demo_perception', 'object_detector'),
    ('demo_pipeline', 'grasp_planner'),
    ('demo_pipeline', 'arm_controller'),
    ('robot_state_publisher', 'robot_state_publisher'),
]


def parameters(executable):
    if executable != 'robot_state_publisher':
        return []
    path = get_package_share_path('demo_pipeline') / 'urdf' / 'panda_with_camera.urdf.xacro'
    urdf = xacro.process_file(str(path)).toxml()
    return [{'robot_description': ParameterValue(urdf, value_type=str)}]


def start_node(context, package, executable):
    arguments = LaunchConfiguration(f'{executable}_args').perform(context)
    return [Node(
        package=package,
        executable=executable,
        parameters=parameters(executable),
        ros_arguments=shlex.split(arguments),
        output='screen',
    )]


def generate_launch_description():
    actions = []
    for package, executable in NODES:
        actions.append(DeclareLaunchArgument(
            f'{executable}_args',
            default_value='',
            description=f'Extra ROS arguments for /{executable}'))
        actions.append(OpaqueFunction(function=start_node, args=[package, executable]))
    return LaunchDescription(actions)
