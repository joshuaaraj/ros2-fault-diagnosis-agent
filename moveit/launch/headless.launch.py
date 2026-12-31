"""MoveIt's own Panda demo with mock hardware, without RViz, and with a way to remap a topic."""
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.launch_description_sources import get_launch_description_from_python_launch_file
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, SetRemap

DEMO = (Path(get_package_share_directory('moveit_resources_panda_moveit_config'))
        / 'launch' / 'demo.launch.py')


def generate_launch_description():
    demo = get_launch_description_from_python_launch_file(str(DEMO))
    return LaunchDescription([
        DeclareLaunchArgument(
            'remap', default_value='',
            description='a ROS remapping rule, such as node_name:/topic:=/other_topic'),
        OpaqueFunction(function=_remap),
        *(entity for entity in demo.entities if not _is_rviz(entity)),
    ])


def _is_rviz(entity):
    return isinstance(entity, Node) and entity.node_package == 'rviz2'


def _remap(context):
    rule = LaunchConfiguration('remap').perform(context)
    if not rule:
        return []
    source, _, target = rule.partition(':=')
    return [SetRemap(source, target)]
