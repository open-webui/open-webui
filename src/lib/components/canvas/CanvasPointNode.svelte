<script lang="ts">
	import { Handle, Position, type NodeProps } from '@xyflow/svelte';

	type $$Props = NodeProps;
</script>

<!-- An arrow's free end: nothing to see or grab here; the arrow's own end dot moves it. Its handles sit at its center. -->
<div class="size-px">
	{#each [Position.Top, Position.Right, Position.Bottom, Position.Left] as position}
		<Handle
			type="source"
			{position}
			id={position}
			isConnectable={false}
			class="canvas-point-handle"
		/>
	{/each}
</div>
