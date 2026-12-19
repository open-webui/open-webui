<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';

	import { user } from '$lib/stores';
	import type { CanvasSource } from '$lib/apis/canvases';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Link from '$lib/components/icons/Link.svelte';

	/** Where a file is linked to, beside its name. */
	export let source: CanvasSource;

	const i18n: typeof i18nType = getContext('i18n');
</script>

<!-- The path is on someone's own machine, so only they see it. -->
<Tooltip
	className="inline-flex align-middle"
	content={source.user === $user?.id
		? $i18n.t('Linked to {{path}}', { path: source.path, interpolation: { escapeValue: false } })
		: $i18n.t('Linked to a machine')}
>
	<Link className="me-0.5 size-3" />
</Tooltip>
