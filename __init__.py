import bpy
from bpy import types

# Constants for socket types and data mappings
SUPPORTED_SOCKET_TYPES = {
    'NodeSocketFloat', 'NodeSocketColor', 'NodeSocketVector', 
    'NodeSocketInt', 'NodeSocketBool', 'NodeSocketString'
}

DATA_TYPE_MAP = {
    'NodeSocketFloat': 'FLOAT',
    'NodeSocketColor': 'FLOAT_COLOR',
    'NodeSocketVector': 'FLOAT_VECTOR',
    'NodeSocketInt': 'INT',
    'NodeSocketBool': 'BOOLEAN',
    'NodeSocketString': 'STRING'
}

GEO_CONTROLLER_NAME = "MatGeo_Controller"
WRAPPER_PREFIX = "MatGeo_"
WRAPPER_COLOR = (0.114, 0.447, 0.369)

def get_material(context):
    """
    Helper to find the material associated with the current node tree context.
    """
    shader_tree = context.space_data.edit_tree
    if not shader_tree or shader_tree.bl_idname != 'ShaderNodeTree':
        return None
        
    active_obj = context.active_object
    if active_obj and hasattr(active_obj.data, 'materials'):
        for material in active_obj.data.materials:
            if material and material.node_tree == shader_tree:
                return material
                
    # Fallback: search all materials
    for material in bpy.data.materials:
        if material.node_tree == shader_tree:
            return material
    return None

def safe_str(value):
    """Safely convert a value to string."""
    try:
        return str(value)
    except:
        return repr(value)

class SHADER_OT_convert_group_params(types.Operator):
    bl_idname = "matgeo.convert_shader_to_geo"
    bl_label = "Convert To MatGeo Group"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        if not context.space_data or context.space_data.tree_type != 'ShaderNodeTree':
            return False
        
        selected_nodes = context.selected_nodes
        if not selected_nodes or len(selected_nodes) != 1:
            return False
            
        node = selected_nodes[0]
        # Must be a group, have a tree, and not already be a wrapper
        return (node.bl_idname == 'ShaderNodeGroup' and 
                node.node_tree and 
                not node.node_tree.name.startswith(WRAPPER_PREFIX))
    
    def execute(self, context):
        material = get_material(context)
        if not material:
            self.report({'ERROR'}, "No material found")
            return {'CANCELLED'}
        
        shader_tree = context.space_data.edit_tree
        selected_group_node = context.selected_nodes[0]
        node_group = selected_group_node.node_tree
        original_location = selected_group_node.location.copy()
        
        # Check for duplicate MatGeo groups with same node group name in this material
        for node in shader_tree.nodes:
            if (node != selected_group_node and 
                node.type == 'GROUP' and 
                node.node_tree and 
                node.node_tree.name.startswith(WRAPPER_PREFIX)):
                
                existing_ng = node.node_tree.get('matgeo_node_group')
                existing_mat = node.node_tree.get('matgeo_material')
                
                if existing_ng == node_group.name and existing_mat == material.name:
                    self.report({'ERROR'}, f"MatGeo group '{node_group.name}' already exists in this material")
                    return {'CANCELLED'}
        
        # --- Collect input socket metadata and default values from Shader Group ---
        input_socket_metadata = {}
        
        for item in node_group.interface.items_tree:
            if (not hasattr(item, 'item_type') or item.item_type != 'SOCKET' or 
                item.in_out != 'INPUT' or item.socket_type not in SUPPORTED_SOCKET_TYPES):
                continue
            
            param_name = item.name
            
            # Store all relevant metadata from the interface item
            metadata = {
                'socket_type': item.socket_type,
                'description': item.description if hasattr(item, 'description') else '',
                'min_value': item.min_value if hasattr(item, 'min_value') else None,
                'max_value': item.max_value if hasattr(item, 'max_value') else None,
                'subtype': item.subtype if hasattr(item, 'subtype') else None,
                'default_value': None
            }

            # Retrieve default value from the actual node socket instance
            try:
                socket_in = selected_group_node.inputs[param_name]
                if hasattr(socket_in, 'default_value'):
                    val = socket_in.default_value
                    # Format values appropriately based on type
                    if item.socket_type == 'NodeSocketColor':
                        metadata['default_value'] = (float(val[0]), float(val[1]), float(val[2]), float(val[3]) if len(val)>3 else 1.0)
                    elif item.socket_type == 'NodeSocketVector':
                        metadata['default_value'] = (float(val[0]), float(val[1]), float(val[2])) if hasattr(val, '__iter__') else (0.0, 0.0, 0.0)
                    elif item.socket_type == 'NodeSocketFloat':
                        metadata['default_value'] = float(val)
                    elif item.socket_type == 'NodeSocketInt':
                        metadata['default_value'] = int(val)
                    elif item.socket_type == 'NodeSocketBool':
                        metadata['default_value'] = bool(val)
                    elif item.socket_type == 'NodeSocketString':
                        metadata['default_value'] = str(val)
            except Exception:
                pass 

            input_socket_metadata[param_name] = metadata
        
        # --- 1. VALIDATION: Check if there are any inputs to convert ---
        if not input_socket_metadata:
            self.report({'ERROR'}, "The selected Shader Group must have at least one supported input (Float, Color, Vector, Int, Bool, String) to be converted.")
            return {'CANCELLED'}
        
        # --- Create or Get Geometry Node Group ---
        geo_group_name = f"MatGeo_{material.name}"
        geo_node_group = bpy.data.node_groups.get(geo_group_name)
        is_new_geo = False
        
        if not geo_node_group:
            # Create new Geometry Node setup
            geo_node_group = bpy.data.node_groups.new(name=geo_group_name, type='GeometryNodeTree')
            is_new_geo = True
            geo_nodes = geo_node_group.nodes
            geo_nodes.clear()
            
            group_input = geo_nodes.new('NodeGroupInput')
            group_output = geo_nodes.new('NodeGroupOutput')
            group_input.location = (-400, 0)
            group_output.location = (600, 0)
            
            geo_node_group.interface.new_socket('Geometry', socket_type='NodeSocketGeometry', in_out='INPUT')
            geo_node_group.interface.new_socket('Geometry', socket_type='NodeSocketGeometry', in_out='OUTPUT')
            
            # Create MatGeo Settings panel
            settings_panel = geo_node_group.interface.new_panel("MatGeo Settings", default_closed=False)
            matid_socket = geo_node_group.interface.new_socket(
                name="MatID", 
                socket_type='NodeSocketInt', 
                in_out='INPUT', 
                parent=settings_panel
            )
            matid_socket.default_value = 0
            matid_socket.min_value = 0
            
            if hasattr(group_input.outputs.get('MatID'), 'default_value'):
                group_input.outputs['MatID'].default_value = 0
            
            # --- Create MatID Switching Logic ---
            mat_index = geo_nodes.new('GeometryNodeInputMaterialIndex')
            mat_index.location = (-200, 100)
            
            math_sub = geo_nodes.new('ShaderNodeMath')
            math_sub.operation = 'SUBTRACT'
            math_sub.location = (-200, 200)
            math_sub.inputs[1].default_value = 1
            geo_node_group.links.new(group_input.outputs['MatID'], math_sub.inputs[0])
            
            compare_index = geo_nodes.new('FunctionNodeCompare')
            compare_index.data_type = 'INT'
            compare_index.operation = 'EQUAL'
            compare_index.location = (0, 150)
            geo_node_group.links.new(mat_index.outputs['Material Index'], compare_index.inputs[2])
            geo_node_group.links.new(math_sub.outputs[0], compare_index.inputs[3])
            
            set_mat_selective = geo_nodes.new('GeometryNodeSetMaterial')
            set_mat_selective.location = (200, 100)
            set_mat_selective.inputs['Material'].default_value = material
            geo_node_group.links.new(group_input.outputs['Geometry'], set_mat_selective.inputs['Geometry'])
            geo_node_group.links.new(compare_index.outputs['Result'], set_mat_selective.inputs['Selection'])
            
            set_mat_all = geo_nodes.new('GeometryNodeSetMaterial')
            set_mat_all.location = (200, -100)
            set_mat_all.inputs['Material'].default_value = material
            set_mat_all.inputs['Selection'].default_value = True
            geo_node_group.links.new(group_input.outputs['Geometry'], set_mat_all.inputs['Geometry'])
            
            compare_zero = geo_nodes.new('FunctionNodeCompare')
            compare_zero.data_type = 'INT'
            compare_zero.operation = 'EQUAL'
            compare_zero.location = (0, -50)
            compare_zero.inputs[3].default_value = 0
            geo_node_group.links.new(group_input.outputs['MatID'], compare_zero.inputs[2])
            
            switch_node = geo_nodes.new('GeometryNodeSwitch')
            switch_node.input_type = 'GEOMETRY'
            switch_node.location = (400, 0)
            geo_node_group.links.new(compare_zero.outputs['Result'], switch_node.inputs['Switch'])
            geo_node_group.links.new(set_mat_selective.outputs['Geometry'], switch_node.inputs['False'])
            geo_node_group.links.new(set_mat_all.outputs['Geometry'], switch_node.inputs['True'])
            
            # The switch is the starting point of the chain for new nodes
            chain_start_socket = switch_node.outputs['Output']
            
            # Initial link to output is created here, which we will break below
            geo_node_group.links.new(chain_start_socket, group_output.inputs['Geometry'])
        else:
            # Existing Group Logic
            geo_nodes = geo_node_group.nodes
            group_input = geo_nodes.get('Group Input')
            group_output = geo_nodes.get('Group Output')
        
        # --- 2. Robust Chain Management: Find and break link to Group Output ---
        
        # Find the node currently connected to the Group Output
        chain_end_socket = None
        for link in list(group_output.inputs['Geometry'].links):
            chain_end_socket = link.from_socket
            # Break the link to output
            geo_node_group.links.remove(link)
            break
            
        # Fallback in case of a new group where chain_start_socket was set above, 
        # or if existing group had an empty chain.
        if not chain_end_socket:
            chain_end_socket = group_input.outputs['Geometry']
        
        # --- Prepare for adding new attributes (Panel and Frame) ---
        panel_name = f"{material.name} - {node_group.name}"
        current_panel = None
        for item in geo_node_group.interface.items_tree:
            if hasattr(item, 'item_type') and item.item_type == 'PANEL' and item.name == panel_name:
                current_panel = item
                break
        if not current_panel:
            try:
                current_panel = geo_node_group.interface.new_panel(panel_name, default_closed=False)
            except:
                pass
        
        # Find or create a Frame for organization
        frame_node = None
        for node in geo_nodes:
            if node.type == 'FRAME' and node.label == panel_name:
                frame_node = node
                break
        if not frame_node:
            frame_node = geo_nodes.new('NodeFrame')
            frame_node.label = panel_name
        
        # Determine placement Y offset (for visual organization)
        last_store_node = None
        for node in geo_nodes:
            if node.type == 'STORE_NAMED_ATTRIBUTE':
                # Find the store node with the lowest Y-coordinate (last visually in the chain)
                if not last_store_node or node.location.y < last_store_node.location.y:
                    last_store_node = node
        y_offset = last_store_node.location.y - 200 if last_store_node else 0
        
        # --- Create Store Named Attributes and Chain Them ---
        new_store_nodes = []
        created_attributes = []
        
        for param_name, metadata in input_socket_metadata.items():
            param_type = metadata['socket_type']
            param_default = metadata['default_value']
            
            attribute_name = f"MatGeo_{material.name}_{node_group.name}_{param_name.replace(' ', '_')}"
            created_attributes.append(attribute_name)
            
            # Create Geo Node Socket
            socket_name = f"{node_group.name} > {param_name}"
            
            if current_panel:
                new_socket = geo_node_group.interface.new_socket(
                    name=socket_name, socket_type=param_type, in_out='INPUT', parent=current_panel
                )
            else:
                new_socket = geo_node_group.interface.new_socket(
                    name=socket_name, socket_type=param_type, in_out='INPUT'
                )
            
            # --- Copy Socket Metadata (Description, Min, Max, Subtype, Default) ---
            if metadata['description']:
                new_socket.description = metadata['description']
            
            if metadata['min_value'] is not None and hasattr(new_socket, 'min_value'):
                new_socket.min_value = metadata['min_value']
            
            if metadata['max_value'] is not None and hasattr(new_socket, 'max_value'):
                new_socket.max_value = metadata['max_value']
            
            if metadata['subtype'] is not None and hasattr(new_socket, 'subtype'):
                new_socket.subtype = metadata['subtype']

            # Apply Default Value
            if param_default is not None and hasattr(new_socket, 'default_value'):
                try:
                    # NOTE: We use the default value read from the Shader Node instance
                    new_socket.default_value = param_default
                except:
                    pass
            
            # Create Store Named Attribute Node
            store_node = geo_nodes.new('GeometryNodeStoreNamedAttribute')
            store_node.name = f"Store_{param_name}"
            store_node.label = f"Store {param_name}"
            store_node.data_type = DATA_TYPE_MAP.get(param_type, 'FLOAT')
            store_node.domain = 'POINT'
            store_node.inputs['Name'].default_value = attribute_name
            store_node.location = (0, y_offset)
            store_node.parent = frame_node
            new_store_nodes.append(store_node)
            
            # Link Input Value
            geo_node_group.links.new(group_input.outputs[socket_name], store_node.inputs['Value'])
            
            # Chain the geometry
            if len(new_store_nodes) == 1:
                # First new store connects to the current end of the entire chain
                geo_node_group.links.new(chain_end_socket, store_node.inputs['Geometry'])
            else:
                # Connect to previous new store
                geo_node_group.links.new(new_store_nodes[-2].outputs['Geometry'], store_node.inputs['Geometry'])
            
            y_offset -= 200
        
        # --- Final Connection: Link last new store to Group Output ---
        if new_store_nodes:
            # The last store node in the new set now connects to the Group Output
            geo_node_group.links.new(new_store_nodes[-1].outputs['Geometry'], group_output.inputs['Geometry'])
        else:
            # Should not happen due to initial check, but as safety, restore the original link
            geo_node_group.links.new(chain_end_socket, group_output.inputs['Geometry'])
        
        # Copy Defaults back to Group Input
        for param_name, metadata in input_socket_metadata.items():
            try:
                socket_name = f"{node_group.name} > {param_name}"
                if socket_name in group_input.outputs and hasattr(group_input.outputs[socket_name], 'default_value'):
                    group_input.outputs[socket_name].default_value = metadata['default_value']
            except:
                pass
        
        # --- Apply Modifier to Object (Skipped for brevity, assume existing modifier logic is fine) ---
        active_object = context.active_object
        if not active_object:
            self.report({'ERROR'}, "No active object")
            return {'CANCELLED'}
        
        modifier_name = f"MatGeo - {material.name}"
        modifier = None
        for mod in active_object.modifiers:
            if mod.type == 'NODES' and mod.node_group == geo_node_group and mod.name == modifier_name:
                modifier = mod
                break
        if not modifier:
            modifier = active_object.modifiers.new(name=modifier_name, type='NODES')
            modifier.node_group = geo_node_group
        
        # Set Modifier Values
        for param_name, metadata in input_socket_metadata.items():
            try:
                socket_name = f"{node_group.name} > {param_name}"
                for item in geo_node_group.interface.items_tree:
                    if hasattr(item, 'name') and item.name == socket_name and hasattr(item, 'identifier'):
                        if item.identifier in modifier:
                            modifier[item.identifier] = metadata['default_value']
                        break
            except:
                pass
        
        # --- Update Shader Tree with Attribute Nodes (Wrapper Group Creation) ---
        # ... (Wrapper group creation logic remains the same) ...
        
        attribute_nodes = []
        for param_name, metadata in input_socket_metadata.items():
            param_type = metadata['socket_type']
            
            attribute_name = f"MatGeo_{material.name}_{node_group.name}_{param_name.replace(' ', '_')}"
            
            # Create Attribute Node
            attr_node = shader_tree.nodes.new('ShaderNodeAttribute')
            attr_node.location = (
                selected_group_node.location.x - 300, 
                selected_group_node.location.y - (len(attribute_nodes) * 80)
            )
            attr_node.attribute_name = attribute_name
            attr_node.label = f"MatGeo: {param_name}"
            
            try:
                # Link Attribute to Shader Group Input
                socket_in = selected_group_node.inputs[param_name]
                # Clear existing links
                for link in list(shader_tree.links):
                    if link.to_socket == socket_in:
                        shader_tree.links.remove(link)
                
                # Determine output socket type
                outputs = attr_node.outputs.get('Fac')
                if param_type == 'NodeSocketColor':
                    outputs = attr_node.outputs.get('Color')
                elif param_type == 'NodeSocketVector':
                    outputs = attr_node.outputs.get('Vector')
                
                if outputs:
                    shader_tree.links.new(outputs, socket_in)
                    attribute_nodes.append(attr_node)
            except:
                pass
        
        if not attribute_nodes:
            self.report({'INFO'}, f"Linked {len(created_attributes)} parameters")
            return {'FINISHED'}
        
        # --- Wrap in Group ---
        for node in shader_tree.nodes:
            node.select = False
        
        selected_group_node.select = True
        shader_tree.nodes.active = selected_group_node
        for node in attribute_nodes:
            node.select = True
        
        try:
            bpy.ops.node.group_make()
        except:
            pass
        
        wrapper_node = None
        for node in shader_tree.nodes:
            if node.select and node.type == 'GROUP':
                wrapper_node = node
                break
        
        if wrapper_node:
            wrapper_group = wrapper_node.node_tree
            wrapper_group.name = f"{WRAPPER_PREFIX}{node_group.name}"
            wrapper_node.name = f"{WRAPPER_PREFIX}{node_group.name}"
            wrapper_node.label = f"MatGeo: {node_group.name}"
            wrapper_node.location = original_location
            wrapper_node.use_custom_color = True
            wrapper_node.color = WRAPPER_COLOR
            wrapper_group.color_tag = 'SCRIPT'
            
            # Clean up and relink outputs
            connected_outputs = set()
            for item in list(wrapper_group.interface.items_tree):
                if hasattr(item, 'in_out'):
                    if item.in_out == 'INPUT':
                        wrapper_group.interface.remove(item)
                    elif item.in_out == 'OUTPUT':
                        connected_outputs.add(item.name)
            
            for item in node_group.interface.items_tree:
                if hasattr(item, 'item_type') and item.item_type == 'SOCKET' and item.in_out == 'OUTPUT':
                    if item.name not in connected_outputs:
                        try:
                            new_out = wrapper_group.interface.new_socket(
                                name=item.name, 
                                socket_type=item.socket_type, 
                                in_out='OUTPUT'
                            )
                            if hasattr(item, 'default_value') and hasattr(new_out, 'default_value'):
                                try:
                                    new_out.default_value = item.default_value
                                except:
                                    pass
                        except:
                            pass
            
            group_output_node = None
            internal_shader_group = None
            for node in wrapper_group.nodes:
                if node.type == 'GROUP_OUTPUT':
                    group_output_node = node
                elif node.type == 'GROUP' and not node.name.startswith(WRAPPER_PREFIX):
                    internal_shader_group = node
            
            if group_output_node and internal_shader_group:
                for out in internal_shader_group.outputs:
                    if out.name in group_output_node.inputs:
                        wrapper_group.links.new(out, group_output_node.inputs[out.name])
            
            # Save Metadata
            wrapper_group['matgeo_attributes'] = safe_str(created_attributes)
            wrapper_group['matgeo_panel'] = panel_name
            wrapper_group['matgeo_material'] = material.name
            wrapper_group['matgeo_node_group'] = node_group.name
            wrapper_group['matgeo_geonode'] = geo_group_name
            
            if context.space_data.path:
                while len(context.space_data.path) > 1:
                    bpy.ops.node.tree_path_parent()
        
        self.report({'INFO'}, f"Linked {len(created_attributes)} parameters")
        return {'FINISHED'}

class SHADER_OT_update_matgeo_group(types.Operator):
    bl_idname = "matgeo.update_matgeo_group"
    bl_label = "Update MatGeo Group"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        if not context.space_data or context.space_data.tree_type != 'ShaderNodeTree':
            return False
        
        selected_nodes = context.selected_nodes
        if not selected_nodes or len(selected_nodes) != 1:
            return False
            
        node = selected_nodes[0]
        return (node.bl_idname == 'ShaderNodeGroup' and 
                node.node_tree and 
                node.node_tree.name.startswith(WRAPPER_PREFIX))
    
    def execute(self, context):
        shader_tree = context.space_data.edit_tree
        wrapper_node = context.selected_nodes[0]
        wrapper_group = wrapper_node.node_tree
        
        # Retrieve Metadata
        material_name = wrapper_group.get('matgeo_material')
        node_group_name = wrapper_group.get('matgeo_node_group')
        panel_name = wrapper_group.get('matgeo_panel')
        geo_group_name = wrapper_group.get('matgeo_geonode')
        
        if not all([material_name, node_group_name, panel_name, geo_group_name]):
            self.report({'ERROR'}, "Missing metadata")
            return {'CANCELLED'}
        
        # Enter Group to find internal shader group
        original_path_len = len(context.space_data.path)
        wrapper_node.select = True
        shader_tree.nodes.active = wrapper_node
        try:
            bpy.ops.node.group_edit(exit=False)
        except:
            self.report({'ERROR'}, "Cannot enter group")
            return {'CANCELLED'}
        
        internal_tree = context.space_data.edit_tree
        internal_shader_group = None
        for node in internal_tree.nodes:
            if node.type == 'GROUP' and not node.name.startswith('MatGeo_'):
                internal_shader_group = node
                break
        
        if not internal_shader_group:
            while len(context.space_data.path) > original_path_len:
                bpy.ops.node.tree_path_parent()
            self.report({'ERROR'}, "No shader group found")
            return {'CANCELLED'}
        
        node_group = internal_shader_group.node_tree
        
        # Exit back
        while len(context.space_data.path) > original_path_len:
            bpy.ops.node.tree_path_parent()
        
        # --- Update Geometry Nodes ---
        geo_node_group = bpy.data.node_groups.get(geo_group_name)
        if not geo_node_group:
            self.report({'ERROR'}, "GeoNode not found")
            return {'CANCELLED'}
        
        geo_nodes = geo_node_group.nodes
        group_input = geo_nodes.get('Group Input')
        group_output = geo_nodes.get('Group Output')
        
        panel = None
        for item in geo_node_group.interface.items_tree:
            if hasattr(item, 'item_type') and item.item_type == 'PANEL' and item.name == panel_name:
                panel = item
                break
        
        frame_node = None
        for node in geo_nodes:
            if node.type == 'FRAME' and node.label == panel_name:
                frame_node = node
                break
        
        # Current Parameters in Shader Group (with full metadata)
        current_params = {}
        for item in node_group.interface.items_tree:
            if (hasattr(item, 'item_type') and item.item_type == 'SOCKET' and 
                item.in_out == 'INPUT' and item.socket_type in SUPPORTED_SOCKET_TYPES):
                
                param_name = item.name
                metadata = {
                    'socket_type': item.socket_type,
                    'description': item.description if hasattr(item, 'description') else '',
                    'min_value': item.min_value if hasattr(item, 'min_value') else None,
                    'max_value': item.max_value if hasattr(item, 'max_value') else None,
                    'subtype': item.subtype if hasattr(item, 'subtype') else None,
                    'default_value': None
                }
                current_params[param_name] = metadata
        
        # --- VALIDATION: Check for empty inputs again
        if not current_params:
            self.report({'ERROR'}, "The original Shader Group is now empty or has no supported inputs.")
            return {'CANCELLED'}
        
        # Old Attributes from metadata
        old_attributes = []
        if 'matgeo_attributes' in wrapper_group:
            import ast
            try:
                old_attributes = ast.literal_eval(wrapper_group['matgeo_attributes'])
            except:
                pass
        
        # Find Existing Geometry Sockets and Attribute Nodes
        existing_sockets = {}
        for item in geo_node_group.interface.items_tree:
            if hasattr(item, 'item_type') and item.item_type == 'SOCKET' and hasattr(item, 'in_out') and item.in_out == 'INPUT':
                if node_group_name and item.name.startswith(f"{node_group_name} > "):
                    param_name_clean = item.name.replace(f"{node_group_name} > ", "")
                    existing_sockets[param_name_clean] = item
        
        existing_store_nodes = {}
        for node in geo_nodes:
            if node.type == 'STORE_NAMED_ATTRIBUTE':
                attr_name = node.inputs['Name'].default_value
                if attr_name.startswith(f"MatGeo_{material_name}_{node_group_name}_"):
                    param_part = attr_name.replace(f"MatGeo_{material_name}_{node_group_name}_", "")
                    existing_store_nodes[param_part] = node
        
        # --- 1. Remove Sockets and Store Nodes for deleted attributes ---
        removed_items = []
        nodes_to_remove = []
        for param_name, socket in existing_sockets.items():
            param_key = param_name.replace(' ', '_')
            if param_name not in current_params:
                removed_items.append(socket)
                if param_key in existing_store_nodes:
                    nodes_to_remove.append(existing_store_nodes[param_key])
        
        # Perform removal and stitching
        if nodes_to_remove:
            first_node = nodes_to_remove[0]
            last_node = nodes_to_remove[-1]
            
            upstream_source = None
            for link in first_node.inputs['Geometry'].links:
                upstream_source = link.from_socket
                break
            
            downstream_targets = []
            for link in last_node.outputs['Geometry'].links:
                downstream_targets.append(link.to_socket)
            
            for node in nodes_to_remove:
                geo_nodes.remove(node)
                
            for s in removed_items:
                try:
                    geo_node_group.interface.remove(s)
                except:
                    pass
            
            # Stitch the chain back together
            if upstream_source and downstream_targets:
                for target in downstream_targets:
                    geo_node_group.links.new(upstream_source, target)

        # --- 2. Find Current End of Chain (after removals) ---
        chain_end_socket = None
        for link in list(group_output.inputs['Geometry'].links):
            chain_end_socket = link.from_socket
            # Break the link to output
            geo_node_group.links.remove(link)
            break
        
        if not chain_end_socket:
             # Fallback to Group Input (shouldn't happen if MatID logic exists)
             chain_end_socket = group_input.outputs['Geometry']

        # Determine insertion offset (for visual organization)
        last_existing_store_node = None
        for node in geo_nodes:
            if node.type == 'STORE_NAMED_ATTRIBUTE':
                if not last_existing_store_node or node.location.y < last_existing_store_node.location.y:
                    last_existing_store_node = node
        y_offset = last_existing_store_node.location.y - 200 if last_existing_store_node else 0
        
        # Capture Defaults from Shader Node instance (Need to re-enter group)
        original_path_len = len(context.space_data.path)
        wrapper_node.select = True
        shader_tree.nodes.active = wrapper_node
        bpy.ops.node.group_edit(exit=False)
        internal_tree = context.space_data.edit_tree
        internal_group_node = None
        for node in internal_tree.nodes:
            if node.type == 'GROUP' and not node.name.startswith('MatGeo_'):
                internal_group_node = node
                break
        if internal_group_node:
            for param_name in current_params.keys():
                try:
                    socket_in = internal_group_node.inputs[param_name]
                    if hasattr(socket_in, 'default_value'):
                        current_params[param_name]['default_value'] = socket_in.default_value
                except:
                    pass
        while len(context.space_data.path) > original_path_len:
            bpy.ops.node.tree_path_parent()
        
        # --- 3. Add New Attributes and Chain Them ---
        new_attrs = []
        added_params = []
        new_store_nodes = []
        
        for param_name, metadata in current_params.items():
            param_type = metadata['socket_type']
            param_default = metadata['default_value']
            
            # Check if socket and store node already exist
            if param_name not in existing_sockets:
                added_params.append(param_name)
                
                attr_name = f"MatGeo_{material_name}_{node_group_name}_{param_name.replace(' ', '_')}"
                new_attrs.append(attr_name)
                
                socket_name = f"{node_group_name} > {param_name}"
                if panel:
                    new_socket = geo_node_group.interface.new_socket(
                        name=socket_name, socket_type=param_type, in_out='INPUT', parent=panel
                    )
                else:
                    new_socket = geo_node_group.interface.new_socket(
                        name=socket_name, socket_type=param_type, in_out='INPUT'
                    )

                # Copy Metadata
                if metadata['description']:
                    new_socket.description = metadata['description']
                if metadata['min_value'] is not None and hasattr(new_socket, 'min_value'):
                    new_socket.min_value = metadata['min_value']
                if metadata['max_value'] is not None and hasattr(new_socket, 'max_value'):
                    new_socket.max_value = metadata['max_value']
                if metadata['subtype'] is not None and hasattr(new_socket, 'subtype'):
                    new_socket.subtype = metadata['subtype']
                
                if param_default is not None and hasattr(new_socket, 'default_value'):
                    try:
                        new_socket.default_value = param_default
                    except:
                        pass
                
                store_node = geo_nodes.new('GeometryNodeStoreNamedAttribute')
                store_node.name = f"Store_{param_name}"
                store_node.label = f"Store {param_name}"
                store_node.data_type = DATA_TYPE_MAP.get(param_type, 'FLOAT')
                store_node.domain = 'POINT'
                store_node.inputs['Name'].default_value = attr_name
                store_node.location = (0, y_offset)
                if frame_node:
                    store_node.parent = frame_node
                
                geo_node_group.links.new(group_input.outputs[socket_name], store_node.inputs['Value'])
                
                # Chain the geometry
                if not new_store_nodes:
                    # First new store connects to the current end of the entire chain
                    geo_node_group.links.new(chain_end_socket, store_node.inputs['Geometry'])
                else:
                    # Connect to previous new store
                    geo_node_group.links.new(new_store_nodes[-1].outputs['Geometry'], store_node.inputs['Geometry'])
                
                new_store_nodes.append(store_node)
                chain_end_socket = store_node.outputs['Geometry'] # Update chain end for next iteration
                y_offset -= 200
            else:
                # Existing sockets/stores are also part of the new list for metadata update
                attr_name = f"MatGeo_{material_name}_{node_group_name}_{param_name.replace(' ', '_')}"
                new_attrs.append(attr_name)
                
                # Update metadata for existing socket
                existing_socket = existing_sockets[param_name]
                if metadata['description']: existing_socket.description = metadata['description']
                if metadata['min_value'] is not None and hasattr(existing_socket, 'min_value'): existing_socket.min_value = metadata['min_value']
                if metadata['max_value'] is not None and hasattr(existing_socket, 'max_value'): existing_socket.max_value = metadata['max_value']
                if metadata['subtype'] is not None and hasattr(existing_socket, 'subtype'): existing_socket.subtype = metadata['subtype']
                if param_default is not None and hasattr(existing_socket, 'default_value'):
                    try: existing_socket.default_value = param_default
                    except: pass
        
        # Reconnect Output
        if chain_end_socket:
            # chain_end_socket holds the output of the last store node (newly added or existing)
            geo_node_group.links.new(chain_end_socket, group_output.inputs['Geometry'])
        
        # Update Metadata
        wrapper_group['matgeo_attributes'] = safe_str(new_attrs)
        
        # Update Shader Nodes (Inside Wrapper)
        # ... (Attribute node updating logic remains the same) ...
        
        original_path_len = len(context.space_data.path)
        wrapper_node.select = True
        shader_tree.nodes.active = wrapper_node
        bpy.ops.node.group_edit(exit=False)
        internal_tree = context.space_data.edit_tree
        
        existing_attr_nodes = {}
        for node in internal_tree.nodes:
            if node.type == 'ATTRIBUTE' and node.attribute_name.startswith('MatGeo_'):
                attr_name = node.attribute_name
                param_part = attr_name.replace(f"MatGeo_{material_name}_{node_group_name}_", "")
                existing_attr_nodes[param_part] = node
        
        internal_group_node = None
        for node in internal_tree.nodes:
            if node.type == 'GROUP' and not node.name.startswith('MatGeo_'):
                internal_group_node = node
                break
        
        if internal_group_node:
            # Add Attribute nodes for newly added parameters
            for param_name in added_params:
                attr_name = f"MatGeo_{material_name}_{node_group_name}_{param_name.replace(' ', '_')}"
                socket_type = current_params[param_name]['socket_type']
                
                attr_node = internal_tree.nodes.new('ShaderNodeAttribute')
                attr_node.location = (
                    internal_group_node.location.x - 300, 
                    internal_group_node.location.y - (len(existing_attr_nodes) * 80)
                )
                attr_node.attribute_name = attr_name
                attr_node.label = f"MatGeo: {param_name}"
                
                try:
                    socket_in = internal_group_node.inputs[param_name]
                    outputs = attr_node.outputs.get('Fac')
                    if socket_type == 'NodeSocketColor':
                        outputs = attr_node.outputs.get('Color')
                    elif socket_type == 'NodeSocketVector':
                        outputs = attr_node.outputs.get('Vector')
                    
                    if outputs:
                        internal_tree.links.new(outputs, socket_in)
                except:
                    pass
                
                existing_attr_nodes[param_name] = attr_node # Add to list for y-offset reference
        
        while len(context.space_data.path) > original_path_len:
            bpy.ops.node.tree_path_parent()
        
        self.report({'INFO'}, f"Updated: +{len(added_params)} -{len(removed_items)}")
        return {'FINISHED'}

class SHADER_OT_revert_matgeo_group(types.Operator):
    bl_idname = "matgeo.revert_matgeo_group"
    bl_label = "Revert MatGeo Group"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        if not context.space_data or context.space_data.tree_type != 'ShaderNodeTree':
            return False
        
        selected_nodes = context.selected_nodes
        if not selected_nodes or len(selected_nodes) != 1:
            return False
            
        node = selected_nodes[0]
        return (node.bl_idname == 'ShaderNodeGroup' and 
                node.node_tree and 
                node.node_tree.name.startswith(WRAPPER_PREFIX))
    
    def execute(self, context):
        shader_tree = context.space_data.edit_tree
        wrapper_node = context.selected_nodes[0]
        wrapper_group = wrapper_node.node_tree
        
        original_location = wrapper_node.location.copy()
        
        # Store connections to restore later
        output_connections = []
        for output in wrapper_node.outputs:
            for link in output.links:
                output_connections.append((output.name, link.to_socket))
        
        # Read Metadata
        attributes = []
        panel_name = wrapper_group.get('matgeo_panel')
        material_name = wrapper_group.get('matgeo_material')
        node_group_name = wrapper_group.get('matgeo_node_group')
        geo_group_name = wrapper_group.get('matgeo_geonode')
        
        if 'matgeo_attributes' in wrapper_group:
            import ast
            try:
                attributes = ast.literal_eval(wrapper_group['matgeo_attributes'])
            except:
                pass
        
        # --- Ungroup (Shader Tree) ---
        original_path_len = len(context.space_data.path)
        wrapper_node.select = True
        shader_tree.nodes.active = wrapper_node
        try:
            bpy.ops.node.group_edit(exit=False)
        except:
            self.report({'ERROR'}, "Cannot enter group")
            return {'CANCELLED'}
        
        internal_tree = context.space_data.edit_tree
        shader_group = None
        attr_nodes = []
        for node in internal_tree.nodes:
            if node.type == 'GROUP' and not node.name.startswith('MatGeo_'):
                shader_group = node
            elif node.type == 'ATTRIBUTE' and node.attribute_name.startswith('MatGeo_'):
                attr_nodes.append(node)
        
        if not shader_group:
            while len(context.space_data.path) > original_path_len:
                bpy.ops.node.tree_path_parent()
            self.report({'ERROR'}, "No shader group")
            return {'CANCELLED'}
        
        for node in internal_tree.nodes:
            node.select = False
        shader_group.select = True
        for node in attr_nodes:
            node.select = True
        
        while len(context.space_data.path) > original_path_len:
            bpy.ops.node.tree_path_parent()
        
        bpy.ops.node.group_ungroup()
        
        restored_group = None
        exposed_attrs = []
        for node in shader_tree.nodes:
            if node.type == 'GROUP' and node.select and not node.name.startswith('MatGeo_'):
                restored_group = node
            elif node.type == 'ATTRIBUTE' and node.select and node.attribute_name.startswith('MatGeo_'):
                exposed_attrs.append(node)
        
        if restored_group:
            restored_group.location = original_location
            for output_name, target_socket in output_connections:
                if output_name in restored_group.outputs:
                    shader_tree.links.new(restored_group.outputs[output_name], target_socket)
        
        for node in exposed_attrs:
            shader_tree.nodes.remove(node)
        
        # --- Clean up Geometry Nodes and Stitch Chain ---
        geo_node_group = bpy.data.node_groups.get(geo_group_name) if geo_group_name else None
        if geo_node_group and attributes:
            geo_nodes = geo_node_group.nodes
            
            # 1. Remove Sockets
            sockets_to_remove = []
            for item in geo_node_group.interface.items_tree:
                if hasattr(item, 'item_type') and item.item_type == 'SOCKET' and hasattr(item, 'in_out') and item.in_out == 'INPUT':
                    if node_group_name and item.name.startswith(f"{node_group_name} > "):
                        param_name = item.name.replace(f"{node_group_name} > ", "")
                        expected_attr = f"MatGeo_{material_name}_{node_group_name}_{param_name.replace(' ', '_')}"
                        if expected_attr in attributes:
                            sockets_to_remove.append(item)
            for s in sockets_to_remove:
                try:
                    geo_node_group.interface.remove(s)
                except:
                    pass
            
            # 2. Remove Store Nodes and stitch links
            nodes_to_remove = []
            for node in geo_nodes:
                if node.type == 'STORE_NAMED_ATTRIBUTE':
                    attr_name = node.inputs['Name'].default_value
                    if attr_name in attributes:
                        nodes_to_remove.append(node)
            
            if nodes_to_remove:
                first_node = nodes_to_remove[0]
                last_node = nodes_to_remove[-1]
                
                upstream_source = None
                for link in first_node.inputs['Geometry'].links:
                    upstream_source = link.from_socket
                    geo_node_group.links.remove(link)
                    break
                
                downstream_targets = []
                for link in last_node.outputs['Geometry'].links:
                    downstream_targets.append(link.to_socket)
                    geo_node_group.links.remove(link)
                
                # Remove the nodes
                for node in nodes_to_remove:
                    geo_nodes.remove(node)
                
                # Stitch the chain: connect upstream source to downstream targets
                if upstream_source and downstream_targets:
                    for target in downstream_targets:
                        geo_node_group.links.new(upstream_source, target)
            
            # 3. Remove Panel and Frame if empty
            if panel_name:
                panel_item = None
                for item in geo_node_group.interface.items_tree:
                    if hasattr(item, 'item_type') and item.item_type == 'PANEL' and item.name == panel_name:
                        panel_item = item
                        break
                if panel_item:
                    is_empty = True
                    for item in geo_node_group.interface.items_tree:
                        if hasattr(item, 'parent_panel') and item.parent_panel == panel_item.identifier:
                            is_empty = False
                            break
                    
                    if is_empty:
                        try:
                            geo_node_group.interface.remove(panel_item)
                        except:
                            pass
                
                frame_node = None
                for node in geo_nodes:
                    if node.type == 'FRAME' and node.label == panel_name:
                        frame_node = node
                        break
                if frame_node:
                    geo_nodes.remove(frame_node)
        
        # Remove Wrapper Group Data if unused
        if wrapper_group.users == 0:
            bpy.data.node_groups.remove(wrapper_group)
        
        self.report({'INFO'}, f"Reverted: removed {len(exposed_attrs)} attrs")
        return {'FINISHED'}

def draw_menu_func(self, context):
    layout = self.layout
    if context.selected_nodes and len(context.selected_nodes) == 1:
        node = context.selected_nodes[0]
        if node.bl_idname == 'ShaderNodeGroup' and node.node_tree:
            layout.separator()
            layout.menu("NODE_MT_matgeo_menu", text="MatGeo", icon='GEOMETRY_NODES')

class NODE_MT_matgeo_menu(types.Menu):
    bl_label = "MatGeo"
    bl_idname = "NODE_MT_matgeo_menu"
    
    def draw(self, context):
        layout = self.layout
        if context.selected_nodes and len(context.selected_nodes) == 1:
            node = context.selected_nodes[0]
            if node.bl_idname == 'ShaderNodeGroup' and node.node_tree:
                if not node.node_tree.name.startswith(WRAPPER_PREFIX):
                    layout.operator("matgeo.convert_shader_to_geo", text="Convert To MatGeo Group", icon='GEOMETRY_NODES')
                else:
                    layout.operator("matgeo.update_matgeo_group", text="Update MatGeo Group", icon='FILE_REFRESH')
                    layout.operator("matgeo.revert_matgeo_group", text="Revert MatGeo Group", icon='LOOP_BACK')

def register():
    bpy.utils.register_class(SHADER_OT_convert_group_params)
    bpy.utils.register_class(SHADER_OT_update_matgeo_group)
    bpy.utils.register_class(SHADER_OT_revert_matgeo_group)
    bpy.utils.register_class(NODE_MT_matgeo_menu)
    bpy.types.NODE_MT_context_menu.append(draw_menu_func)

def unregister():
    bpy.types.NODE_MT_context_menu.remove(draw_menu_func)
    bpy.utils.unregister_class(NODE_MT_matgeo_menu)
    bpy.utils.unregister_class(SHADER_OT_revert_matgeo_group)
    bpy.utils.unregister_class(SHADER_OT_update_matgeo_group)
    bpy.utils.unregister_class(SHADER_OT_convert_group_params)