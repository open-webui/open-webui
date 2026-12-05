<script lang="ts">
	import { getContext, onMount } from 'svelte';

	import { config, user } from '$lib/stores';
	import { getUsers } from '$lib/apis/users';

	const i18n: any = getContext('i18n');

	let total = 0;

	onMount(async () => {
		if ($user?.role !== 'admin' || $config?.license_metadata) return;
		const res = await getUsers(localStorage.token).catch(() => null);
		total = res?.total ?? 0;
	});
</script>

{#if !$config?.license_metadata && total > 50}
	<!-- LICENSE covers the Open WebUI branding narrative here.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	<div class="mt-3 mb-3 pt-6 pb-1 text-base-700 dark:text-base-300">
		<div class="max-w-3xl text-xs leading-5">
			<div class="text-base-900 dark:text-base-100">
				<!-- LICENSE covers this Open WebUI wordmark.
				Do not alter, remove, obscure, or replace it except as LICENSE permits:
				https://docs.openwebui.com/license. -->
				{$i18n.t('Running Open WebUI for a team?')}
			</div>
			<div class="mt-2 space-y-2">
				<p>
					<!-- LICENSE covers this Open WebUI branding copy.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					{$i18n.t(
						'You have more than 50 users, which often means this workspace is supporting organizational use. Open WebUI is free to use as-is, with no restrictions or hidden limits, and we want to keep it that way.'
					)}
				</p>
				<p class="text-base-500 dark:text-base-400">
					<!-- LICENSE covers this Open WebUI branding copy.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					{$i18n.t(
						'By supporting the project through sponsorship or an enterprise license, you help us stay independent, ship new features faster, improve stability, and grow Open WebUI for the long haul.'
					)}
				</p>
				<p class="text-base-500 dark:text-base-400">
					{$i18n.t(
						'Enterprise licenses can also include dedicated support, customization options, and more, at a fraction of the cost of building and maintaining this stack internally.'
					)}
				</p>
			</div>

			<div class="mt-2 flex items-center gap-3">
				<a
					class="text-xs text-base-700 underline transition hover:text-base-900 dark:text-base-300 dark:hover:text-base-100"
					href="https://docs.openwebui.com/enterprise"
					target="_blank"
					rel="noreferrer"
				>
					{$i18n.t('Enterprise licensing')}
				</a>
				<a
					class="text-xs text-base-500 underline transition hover:text-base-900 dark:text-base-500 dark:hover:text-base-100"
					href="https://github.com/sponsors/open-webui"
					target="_blank"
					rel="noreferrer"
				>
					{$i18n.t('Sponsor on GitHub')}
				</a>
			</div>
		</div>
	</div>
{/if}
