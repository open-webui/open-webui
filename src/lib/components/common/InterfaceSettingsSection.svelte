<script lang="ts">
	import { getContext } from 'svelte';
	import ModelSettingsSection from '$lib/components/workspace/Models/ModelSettingsSection.svelte';

	const i18n: any = getContext('i18n');

	export let title = '';
	export let headingClass = '';
	// Embedded in the admin defaults, each section collapses like a model editor row.
	export let collapsible = false;
	export let configured = 0;
</script>

{#if collapsible}
	<ModelSettingsSection
		label={title}
		summary={configured ? `${configured} ${$i18n.t('settings configured')}` : ''}
	>
		<div class="flex flex-col gap-2">
			<slot />
		</div>
	</ModelSettingsSection>
{:else}
	<!-- Flat, the heading and rows stay direct items of the settings column. -->
	<div class="contents">
		<h3 class={headingClass}>{title}</h3>
		<slot />
	</div>
{/if}
