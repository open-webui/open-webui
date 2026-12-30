<script lang="ts">
	const i18n = getContext('i18n');
	import { getContext } from 'svelte';
	import { v4 as uuidv4 } from 'uuid';
	import { config } from '$lib/stores';
	import Badge from '$lib/components/common/Badge.svelte';
	export let id = `password-input-${uuidv4()}`;
	export let value: string = '';
	export let placeholder = '';
	export let type = 'text';
	export let required = false;
	export let readOnly = false;
	export let variant: 'plain' | 'settings' = 'plain';
	export let outerClassName = 'flex flex-1';
	export let inputClassName = '';
	export let showButtonClassName = '';
	export let screenReader = true;
	export let autocomplete = 'off';
	export let name: string | undefined = undefined;
	let className = '';
	export { className as class };

	let show = false;

	// Names a secret in a secret manager, so there is nothing to hide.
	$: secretProvider = ($config?.secret_providers ?? []).find(({ pattern }) =>
		new RegExp(`^(?:${pattern})`).test(`${value ?? ''}`.trim())
	);
	$: visible = show || !!secretProvider;

	$: outerClass =
		variant === 'settings'
			? `${outerClassName} h-7 items-center rounded-lg border border-base-100/50 bg-base-50/40 px-2 transition-colors focus-within:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:focus-within:border-blue-500`
			: outerClassName;
	$: inputBaseClass =
		variant === 'settings'
			? 'min-w-0 flex-1 bg-transparent text-xs text-base-700 outline-hidden placeholder:text-base-300 disabled:text-base-500 dark:text-base-300 dark:placeholder:text-base-700'
			: 'w-full bg-transparent py-0.5 text-sm outline-hidden';
	$: resolvedInputClass = `${inputBaseClass} ${variant === 'plain' ? className : ''} ${inputClassName} ${
		visible ? '' : 'password'
	}`;
	$: buttonClass =
		variant === 'settings'
			? `min-w-6 ps-2 bg-transparent text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-300 ${showButtonClassName}`
			: `min-w-6 ps-1.5 bg-transparent transition ${showButtonClassName}`;
</script>

<div class="relative {outerClass}">
	{#if screenReader}
		<label class="sr-only" for={id}>{placeholder || $i18n.t('Password')}</label>
	{/if}
	<input
		{id}
		class={resolvedInputClass}
		{placeholder}
		type={type === 'password' && !visible ? 'password' : 'text'}
		bind:value
		{name}
		required={required && !readOnly}
		disabled={readOnly}
		{autocomplete}
	/>
	{#if secretProvider}
		<Badge type="subtle" content={$i18n.t(secretProvider.label)} />
	{:else}
		<button
			class={buttonClass}
			type="button"
			aria-pressed={show}
			aria-label={$i18n.t('Make password visible in the user interface')}
			on:click={(e) => {
				e.preventDefault();
				show = !show;
			}}
		>
			{#if show}
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 16 16"
					fill="currentColor"
					aria-hidden="true"
					class="size-4"
				>
					<path
						fill-rule="evenodd"
						d="M3.28 2.22a.75.75 0 0 0-1.06 1.06l10.5 10.5a.75.75 0 1 0 1.06-1.06l-1.322-1.323a7.012 7.012 0 0 0 2.16-3.11.87.87 0 0 0 0-.567A7.003 7.003 0 0 0 4.82 3.76l-1.54-1.54Zm3.196 3.195 1.135 1.136A1.502 1.502 0 0 1 9.45 8.389l1.136 1.135a3 3 0 0 0-4.109-4.109Z"
						clip-rule="evenodd"
					/>
					<path
						d="m7.812 10.994 1.816 1.816A7.003 7.003 0 0 1 1.38 8.28a.87.87 0 0 1 0-.566 6.985 6.985 0 0 1 1.113-2.039l2.513 2.513a3 3 0 0 0 2.806 2.806Z"
					/>
				</svg>
			{:else}
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 16 16"
					fill="currentColor"
					class="size-4"
					aria-hidden="true"
				>
					<path d="M8 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z" />
					<path
						fill-rule="evenodd"
						d="M1.38 8.28a.87.87 0 0 1 0-.566 7.003 7.003 0 0 1 13.238.006.87.87 0 0 1 0 .566A7.003 7.003 0 0 1 1.379 8.28ZM11 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
						clip-rule="evenodd"
					/>
				</svg>
			{/if}
		</button>
	{/if}
</div>
