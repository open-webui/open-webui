<script lang="ts">
	import { canEditInterface as allowInterface } from '$lib/utils/settings-access';
	import { createEventDispatcher, onMount, getContext } from 'svelte';
	import { getLanguages, changeLanguage, applyDirection } from '$lib/i18n';
	const dispatch = createEventDispatcher();

	import { config, theme, user } from '$lib/stores';
	import { DEFAULT_THEME_COLORS, getThemeColors, setTheme, setThemeColors } from '$lib/utils/theme';

	const i18n: any = getContext('i18n');

	import InterfaceSettings from '$lib/components/common/InterfaceSettings.svelte';
	import UserSettingRow from './UserSettingRow.svelte';
	import UserSettingSection from './UserSettingSection.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	export let saveSettings: Function;
	export let personalSettingsValue: Record<string, any> = {};

	// General
	let selectedTheme = 'system';
	$: selectedTheme = $theme;

	// Background and text colour for the current mode; the rest of the palette is mixed from them.
	let themeColors = getThemeColors();
	$: mode = ($theme, document.documentElement.classList.contains('dark') ? 'dark' : 'light') as
		| 'light'
		| 'dark';
	$: modeColors = themeColors[mode] ?? DEFAULT_THEME_COLORS[mode];

	const setModeColor = (key: 'bg' | 'fg', value: string) => {
		themeColors = { ...themeColors, [mode]: { ...modeColors, [key]: value } };
		setThemeColors(themeColors);
	};

	let languages: Awaited<ReturnType<typeof getLanguages>> = [];
	let lang = $i18n.language;
	let langByKey = false;
	const applyLanguage = () => {
		if (lang !== $i18n.language) changeLanguage(lang);
	};
	let layoutDirection = localStorage.getItem('layoutDirection') ?? '';

	let interfaceSettings: any;
	$: canEditInterface = allowInterface({ user: $user, config: $config });

	onMount(async () => {
		languages = await getLanguages();

		if (!$config?.features?.enable_easter_eggs) {
			languages = languages.filter((l) => l.code !== 'dg-DG');
		}
	});
</script>

<form
	class="flex flex-col h-full justify-between text-sm"
	id="tab-general"
	on:submit|preventDefault={async () => {
		await interfaceSettings?.save();
		dispatch('save');
	}}
>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		<UserSettingSection
			title={$i18n.t('settings.personal.general.sections.themeAndLanguage.title')}
			first
			className="[&>div]:gap-1.5"
		>
			<UserSettingRow
				label={$i18n.t('settings.personal.general.theme.label')}
				description={$i18n.t('settings.personal.general.theme.description')}
				let:labelId
			>
				<SettingsSelect
					id={`${labelId}-control`}
					bind:value={selectedTheme}
					placeholder={$i18n.t('Select a theme')}
					on:change={() => setTheme(selectedTheme)}
				>
					<option value="system">⚙️ {$i18n.t('System')}</option>
					<option value="dark">🌑 {$i18n.t('Dark')}</option>
					<option value="light">☀️ {$i18n.t('Light')}</option>
				</SettingsSelect>
			</UserSettingRow>

			<UserSettingRow
				label={$i18n.t('settings.personal.general.themeColors.label')}
				description={$i18n.t('settings.personal.general.themeColors.description')}
				let:labelId
			>
				<div class="flex items-center gap-2" role="group" aria-labelledby={labelId}>
					{#if themeColors[mode]}
						<button
							type="button"
							class="text-xs text-base-500 transition-colors hover:text-base-900 dark:hover:text-base-0"
							on:click={() => {
								themeColors = { ...themeColors, [mode]: undefined };
								setThemeColors(themeColors);
							}}
						>
							{$i18n.t('Reset')}
						</button>
					{/if}
					{#each [{ key: 'bg', label: $i18n.t('settings.personal.general.themeColors.background') }, { key: 'fg', label: $i18n.t('settings.personal.general.themeColors.text') }] as item (item.key)}
						<input
							type="color"
							class="size-5 cursor-pointer appearance-none rounded-full border border-base-200 bg-transparent p-0 dark:border-base-700 [&::-webkit-color-swatch]:rounded-full [&::-webkit-color-swatch]:border-none [&::-webkit-color-swatch-wrapper]:p-0 [&::-moz-color-swatch]:rounded-full [&::-moz-color-swatch]:border-none"
							title={item.label}
							aria-label={item.label}
							value={modeColors[item.key]}
							on:input={(e) => setModeColor(item.key, e.currentTarget.value)}
						/>
					{/each}
				</div>
			</UserSettingRow>

			<UserSettingRow
				label={$i18n.t('settings.personal.general.language.label')}
				description={$i18n.t('settings.personal.general.language.description')}
				let:labelId
			>
				<SettingsSelect
					id={`${labelId}-control`}
					bind:value={lang}
					placeholder={$i18n.t('Select a language')}
					on:pointerdown={() => (langByKey = false)}
					on:keydown={(e) => {
						if (e.key === 'Enter') applyLanguage();
						else langByKey = true;
					}}
					on:change={() => {
						if (!langByKey) applyLanguage();
					}}
					on:blur={applyLanguage}
				>
					{#each languages as language}
						<option value={language['code']}>{language['title']}</option>
					{/each}
				</SettingsSelect>
			</UserSettingRow>
			{#if $i18n.dir($i18n.language) === 'rtl'}
				<UserSettingRow
					label={$i18n.t('Layout direction')}
					description={$i18n.t('Follow the language, or choose a direction.')}
					let:labelId
				>
					<SettingsSelect
						id={`${labelId}-control`}
						bind:value={layoutDirection}
						on:change={() => {
							if (layoutDirection) localStorage.setItem('layoutDirection', layoutDirection);
							else localStorage.removeItem('layoutDirection');
							applyDirection();
						}}
					>
						<option value="">{$i18n.t('Auto')}</option>
						<option value="rtl">{$i18n.t('Right to left')}</option>
						<option value="ltr">{$i18n.t('Left to right')}</option>
					</SettingsSelect>
				</UserSettingRow>
			{/if}
			{#if $i18n.language === 'en-US' && !($config?.license_metadata ?? false)}
				<div class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t("Couldn't find your language?")}
					<a
						class="font-normal underline text-base-500 dark:text-base-400"
						href="https://docs.openwebui.com/contributing#translate-the-ui"
						target="_blank"
					>
						<!-- LICENSE covers this Open WebUI wordmark.
						Do not alter, remove, obscure, or replace it except as LICENSE permits:
						https://docs.openwebui.com/license. -->
						{$i18n.t('Help us translate Open WebUI!')}
					</a>
				</div>
			{/if}
		</UserSettingSection>

		{#if canEditInterface}
			<div class="mt-8">
				<InterfaceSettings bind:this={interfaceSettings} {saveSettings} {personalSettingsValue} />
			</div>
		{/if}
	</div>

	{#if canEditInterface}
		<div class="shrink-0 flex justify-end pt-3 text-sm font-normal">
			<button
				class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
				type="submit"
			>
				{$i18n.t('Save')}
			</button>
		</div>
	{/if}
</form>
