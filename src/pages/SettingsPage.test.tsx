import assert from 'node:assert/strict';
import test from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';

const globalWithMeta = globalThis as typeof globalThis & {
  window?: Record<string, unknown>;
};

const sampleWorkspacePayload = {
  id: 'ws-sync-1',
  name: 'IsmaNEWS Tamil Desk',
  owner: 'owner-1',
  role: 'owner',
  timezone: 'Asia/Kolkata',
  automation_mode: 'automatic',
  automation_paused: false,
  daily_news_limit: 12,
  schedule_mode: 'rolling_24_7',
  cycle_interval_minutes: 120,
  cycle_start_time_ist: '00:00',
  image_post_offset_1_minutes: 5,
  image_post_offset_2_minutes: 10,
  daily_reel_target: 12,
  daily_image_target: 24,
  daily_batch_size: 5,
  morning_reel_slots: ['07:30', '08:30', '09:30', '11:30', '13:30'],
  evening_reel_slots: ['19:30', '20:15', '21:00', '21:45', '22:30'],
  auto_reel_pipeline_enabled: false,
  auto_24_7_enabled: true,
  auto_approve_verified_content: true,
  auto_prepare_ig_containers: true,
  max_missed_cycles_per_tick: 1,
  preferred_languages: ['ta'],
  preferred_categories: ['Tamil Nadu'],
  default_region: 'India / Tamil Nadu',
  auto_discover_licensed_images: true,
  auto_approve_verified_cc_images: false,
};

function makeDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

function assertCheckboxChecked(html: string, fieldName: string, expectedChecked: boolean, label: string) {
  const inputRe = new RegExp(`<input[^>]*name="${fieldName}"[^>]*>`, 'i');
  const match = html.match(inputRe);
  assert.ok(match, `${label}: expected checkbox input[name="${fieldName}"] to render`);
  const isChecked = /\schecked(=|(?:\s|>|\/))/.test(match[0]);
  assert.equal(
    isChecked,
    expectedChecked,
    `${label}: expected ${fieldName} checked=${expectedChecked}, tag=${match[0]}`
  );
}

test('SettingsPage keeps persisted auto_24_7_enabled and auto_approve_verified_content checked on desktop and mobile', async () => {
  const { SettingsPage } = await import('./SettingsPage');
  const { useAppStore, mapApiWorkspace } = await import('../stores/useAppStore');

  const mapped = mapApiWorkspace(sampleWorkspacePayload);
  assert.equal(mapped.auto247Enabled, true);
  assert.equal(mapped.autoApproveVerifiedContent, true);
  assert.equal(mapped.autoReelPipelineEnabled, false);

  const origUseSyncExternalStore = React.useSyncExternalStore;
  const origWindow = globalWithMeta.window;
  useAppStore.setState({
    authStatus: 'authenticated',
    isDemoMode: false,
    backendConnected: true,
    user: {
      id: 'owner-1',
      email: 'owner@example.com',
      fullName: 'Owner',
      profile: {
        avatarUrl: '',
        jobTitle: 'Editor',
        preferredLanguage: 'ta',
        timezone: 'Asia/Kolkata',
        theme: 'dark',
      },
    },
    workspaces: [mapped],
    activeWorkspaceId: mapped.id,
  });
  // React 19 renderToStaticMarkup reads Zustand's server snapshot (internal closure api.getInitialState).
  // Forward the live getSnapshot so static markup renders the current store state without mutating production code.
  React.useSyncExternalStore = ((subscribe, getSnapshot) =>
    origUseSyncExternalStore(subscribe, getSnapshot, getSnapshot)) as typeof React.useSyncExternalStore;

  try {
    for (const viewport of [
      { name: 'desktop', width: 1440, height: 900 },
      { name: 'mobile', width: 390, height: 844 },
    ]) {
      globalWithMeta.window = {
        innerWidth: viewport.width,
        innerHeight: viewport.height,
        localStorage: {
          getItem: () => mapped.id,
          setItem: () => {},
          removeItem: () => {},
          clear: () => {},
          key: () => null,
          length: 1,
        } satisfies Storage,
        matchMedia: (query: string) =>
          ({
            matches: viewport.width <= 768 && query.includes('max-width'),
            media: query,
            onchange: null,
            addEventListener: () => {},
            removeEventListener: () => {},
            addListener: () => {},
            removeListener: () => {},
            dispatchEvent: () => false,
          }) as MediaQueryList,
      } as unknown as typeof globalWithMeta.window;

      const html = renderToStaticMarkup(
        React.createElement(MemoryRouter, { initialEntries: ['/settings'] }, React.createElement(SettingsPage))
      );

      assertCheckboxChecked(html, 'auto_24_7_enabled', true, viewport.name);
      assertCheckboxChecked(html, 'auto_approve_verified_content', true, viewport.name);
    }

    // Also confirm false persisted settings stay unchecked (never auto-enabled).
    const disabledWs = mapApiWorkspace({
      ...sampleWorkspacePayload,
      auto_24_7_enabled: false,
      auto_approve_verified_content: false,
    });
    useAppStore.setState({ workspaces: [disabledWs], activeWorkspaceId: disabledWs.id });
    const disabledHtml = renderToStaticMarkup(
      React.createElement(MemoryRouter, { initialEntries: ['/settings'] }, React.createElement(SettingsPage))
    );
    assertCheckboxChecked(disabledHtml, 'auto_24_7_enabled', false, 'desktop-disabled');
    assertCheckboxChecked(disabledHtml, 'auto_approve_verified_content', false, 'desktop-disabled');
  } finally {
    React.useSyncExternalStore = origUseSyncExternalStore;
    globalWithMeta.window = origWindow;
  }
});

test('hasCompleteWorkspacePolicyFields detects partial /auth/profile/ workspace payloads and loadUserWorkspaces restores persisted true flags', async () => {
  const { useAppStore, hasCompleteWorkspacePolicyFields, mapApiWorkspace } = await import('../stores/useAppStore');
  const apiMod = await import('../services/api');

  const partialProfileWorkspace = {
    id: sampleWorkspacePayload.id,
    name: sampleWorkspacePayload.name,
    owner: sampleWorkspacePayload.owner,
    role: 'owner',
    timezone: 'Asia/Kolkata',
    automation_mode: 'automatic',
    automation_paused: false,
    daily_news_limit: 12,
    default_region: 'India / Tamil Nadu',
    preferred_languages: ['ta'],
    preferred_categories: ['Tamil Nadu'],
  };

  assert.equal(hasCompleteWorkspacePolicyFields(partialProfileWorkspace), false);
  assert.equal(hasCompleteWorkspacePolicyFields(sampleWorkspacePayload), true);

  // Starting from a partial payload maps missing booleans to false; refreshing via loadUserWorkspaces restores true.
  useAppStore.setState({
    authStatus: 'authenticated',
    workspaces: [mapApiWorkspace(partialProfileWorkspace)],
    activeWorkspaceId: sampleWorkspacePayload.id,
  });

  const origGet = apiMod.apiClient.get.bind(apiMod.apiClient);
  apiMod.apiClient.get = (async (url: string) => {
    if (url === '/workspaces/') {
      return { data: { count: 1, next: null, previous: null, results: [sampleWorkspacePayload] } };
    }
    return { data: { results: [] } };
  }) as typeof apiMod.apiClient.get;

  try {
    await useAppStore.getState().loadUserWorkspaces();
    const ws = useAppStore.getState().workspaces[0];
    assert.ok(ws, 'Workspace should remain present after refresh');
    assert.equal(ws.auto247Enabled, true);
    assert.equal(ws.autoApproveVerifiedContent, true);
    assert.equal(ws.autoReelPipelineEnabled, false);
  } finally {
    apiMod.apiClient.get = origGet;
  }
});

test('stale loadUserWorkspaces response cannot overwrite a newer syncWorkspaceFromApi policy update', async () => {
  const { useAppStore, mapApiWorkspace } = await import('../stores/useAppStore');
  const apiMod = await import('../services/api');

  const staleWorkspace = {
    ...sampleWorkspacePayload,
    auto_24_7_enabled: false,
    auto_approve_verified_content: false,
  };

  useAppStore.setState({
    authStatus: 'authenticated',
    workspaces: [mapApiWorkspace(staleWorkspace)],
    activeWorkspaceId: sampleWorkspacePayload.id,
  });

  const deferredList = makeDeferred<{ data: { results: (typeof staleWorkspace)[] } }>();
  const origGet = apiMod.apiClient.get.bind(apiMod.apiClient);
  apiMod.apiClient.get = (async () => deferredList.promise) as unknown as typeof apiMod.apiClient.get;

  try {
    const staleFetchPromise = useAppStore.getState().loadUserWorkspaces();

    // Policy mutation completes while the earlier GET /workspaces/ request is still in flight.
    useAppStore.getState().syncWorkspaceFromApi(sampleWorkspacePayload);

    // Earlier stale GET finally resolves with old false values.
    deferredList.resolve({ data: { results: [staleWorkspace] } });
    await staleFetchPromise;

    const current = useAppStore.getState().workspaces[0];
    assert.equal(current.auto247Enabled, true, 'Stale fetch must not revert auto_24_7_enabled to false');
    assert.equal(
      current.autoApproveVerifiedContent,
      true,
      'Stale fetch must not revert auto_approve_verified_content to false'
    );
  } finally {
    apiMod.apiClient.get = origGet;
  }
});

test('SettingsPage renders all 8 Media Discovery Providers toggles and reflects persisted boolean state', async () => {
  const { SettingsPage } = await import('./SettingsPage');
  const { useAppStore, mapApiWorkspace } = await import('../stores/useAppStore');

  // Defaults keep optional providers and text-only fallback OFF while Wikimedia stays ON
  const defaultMapped = mapApiWorkspace(sampleWorkspacePayload);
  assert.equal(defaultMapped.enableWikimediaCommons, true);
  assert.equal(defaultMapped.enablePexels, false);
  assert.equal(defaultMapped.enableUnsplash, false);
  assert.equal(defaultMapped.enableNasaMedia, false);
  assert.equal(defaultMapped.enableStockVideoFallback, false);
  assert.equal(defaultMapped.enableIllustrativePhotoFallback, false);
  assert.equal(defaultMapped.enableAiIllustrationFallback, false);
  assert.equal(defaultMapped.enableTextOnlyFallback, false);

  const customMapped = mapApiWorkspace({
    ...sampleWorkspacePayload,
    enable_wikimedia_commons: true,
    enable_pexels: true,
    enable_unsplash: false,
    enable_nasa_media: true,
    enable_stock_video_fallback: true,
    enable_illustrative_photo_fallback: true,
    enable_ai_illustration_fallback: false,
    enable_text_only_fallback: false,
  });

  const origUseSyncExternalStore = React.useSyncExternalStore;
  const origWindow = globalWithMeta.window;
  useAppStore.setState({
    authStatus: 'authenticated',
    isDemoMode: false,
    backendConnected: true,
    workspaces: [customMapped],
    activeWorkspaceId: customMapped.id,
  });
  React.useSyncExternalStore = ((subscribe, getSnapshot) =>
    origUseSyncExternalStore(subscribe, getSnapshot, getSnapshot)) as typeof React.useSyncExternalStore;
  globalWithMeta.window = {
    innerWidth: 1440,
    innerHeight: 900,
    localStorage: {
      getItem: () => customMapped.id,
      setItem: () => {},
      removeItem: () => {},
      clear: () => {},
      key: () => null,
      length: 1,
    } satisfies Storage,
    matchMedia: () =>
      ({
        matches: false,
        media: '',
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }) as MediaQueryList,
  } as unknown as typeof globalWithMeta.window;

  try {
    const html = renderToStaticMarkup(
      React.createElement(MemoryRouter, { initialEntries: ['/settings'] }, React.createElement(SettingsPage))
    );
    assert.ok(html.includes('Media Discovery Providers'), 'Expected Media Discovery Providers heading');
    assertCheckboxChecked(html, 'enable_wikimedia_commons', true, 'media-providers');
    assertCheckboxChecked(html, 'enable_pexels', true, 'media-providers');
    assertCheckboxChecked(html, 'enable_unsplash', false, 'media-providers');
    assertCheckboxChecked(html, 'enable_nasa_media', true, 'media-providers');
    assertCheckboxChecked(html, 'enable_stock_video_fallback', true, 'media-providers');
    assertCheckboxChecked(html, 'enable_illustrative_photo_fallback', true, 'media-providers');
    assertCheckboxChecked(html, 'enable_ai_illustration_fallback', false, 'media-providers');
    assertCheckboxChecked(html, 'enable_text_only_fallback', false, 'media-providers');
  } finally {
    React.useSyncExternalStore = origUseSyncExternalStore;
    globalWithMeta.window = origWindow;
  }
});

test('SettingsPage renders persisted Default Automation Voice and pickPreferredVoiceForLanguage respects Valluvar', async () => {
  const { SettingsPage } = await import('./SettingsPage');
  const { useAppStore, mapApiWorkspace } = await import('../stores/useAppStore');
  const { DEFAULT_VOICE_OPTIONS, pickPreferredVoiceForLanguage } = await import('../data/voices');

  const mapped = mapApiWorkspace({
    ...sampleWorkspacePayload,
    default_automation_voice_id: 'ta-IN-ValluvarNeural',
  });
  assert.equal(mapped.defaultAutomationVoiceId, 'ta-IN-ValluvarNeural');

  // Helper prefers persisted workspace default (Valluvar) over alphabetical Pallavi for Tamil,
  // while keeping English default unaffected.
  assert.equal(
    pickPreferredVoiceForLanguage(DEFAULT_VOICE_OPTIONS, 'ta', mapped.defaultAutomationVoiceId)?.voice_id,
    'ta-IN-ValluvarNeural'
  );
  assert.equal(
    pickPreferredVoiceForLanguage(DEFAULT_VOICE_OPTIONS, 'en', mapped.defaultAutomationVoiceId)?.voice_id,
    'en-IN-NeerjaNeural'
  );
  assert.equal(
    pickPreferredVoiceForLanguage(DEFAULT_VOICE_OPTIONS, 'ta', '')?.voice_id,
    'ta-IN-PallaviNeural'
  );

  const origUseSyncExternalStore = React.useSyncExternalStore;
  const origWindow = globalWithMeta.window;
  useAppStore.setState({
    authStatus: 'authenticated',
    isDemoMode: false,
    backendConnected: true,
    workspaces: [mapped],
    activeWorkspaceId: mapped.id,
  });
  React.useSyncExternalStore = ((subscribe, getSnapshot) =>
    origUseSyncExternalStore(subscribe, getSnapshot, getSnapshot)) as typeof React.useSyncExternalStore;
  globalWithMeta.window = {
    innerWidth: 1440,
    innerHeight: 900,
    localStorage: {
      getItem: () => mapped.id,
      setItem: () => {},
      removeItem: () => {},
      clear: () => {},
      key: () => null,
      length: 1,
    } satisfies Storage,
    matchMedia: () =>
      ({
        matches: false,
        media: '',
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }) as MediaQueryList,
  } as unknown as typeof globalWithMeta.window;

  try {
    const html = renderToStaticMarkup(
      React.createElement(MemoryRouter, { initialEntries: ['/settings'] }, React.createElement(SettingsPage))
    );
    assert.ok(html.includes('Default Automation Voice'), 'Expected Default Automation Voice heading/label');
    assert.ok(
      /<select[^>]*name="default_automation_voice_id"[^>]*>/i.test(html),
      'Expected select[name="default_automation_voice_id"] dropdown'
    );
    assert.ok(
      /<option[^>]*value="ta-IN-ValluvarNeural"[^>]*selected(?:=""|(?:\s|>))/i.test(html),
      'Expected ta-IN-ValluvarNeural option to be selected from persisted workspace state'
    );
  } finally {
    React.useSyncExternalStore = origUseSyncExternalStore;
    globalWithMeta.window = origWindow;
  }
});
