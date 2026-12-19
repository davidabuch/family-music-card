const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const root = path.resolve(__dirname, '..');

function environment() {
  const clock = {now: 0};
  const timers = new Map();
  let timerId = 0;
  class DateMock extends Date { static now() { return clock.now; } }
  const timer = (fn, ms) => {
    const id = ++timerId;
    timers.set(id, fn);
    if (ms <= 1500) queueMicrotask(() => {
      if (timers.delete(id)) { clock.now += ms; fn(); }
    });
    return id;
  };
  const element = {textContent: '', classList: {add(){}, remove(){}},
    setAttribute(){}, removeAttribute(){}};
  const context = vm.createContext({
    Date: DateMock, clock, AbortController, crypto: {randomUUID}, console: {info(){}, warn(){}, error(){}},
    localStorage: {getItem(){return null}, setItem(){}}, sessionStorage: {setItem(){}},
    document: {querySelector(){return element}, querySelectorAll(){return []}, documentElement:{dataset:{}}},
    window: {setTimeout: timer, clearTimeout: id => timers.delete(id), customCards: []},
    setInterval(){}, clearInterval(){}, clearTimeout: id => timers.delete(id),
    HTMLElement: class {attachShadow(){this.shadowRoot = {getElementById(){return element}}}},
    customElements: {get(){}, define(){}}, navigator: {},
  });
  return {context, timers, run: code => vm.runInContext(code, context)};
}

function standalone() {
  const env = environment();
  env.run(fs.readFileSync(path.join(root, 'standalone/web/app.js'), 'utf8').replace(/\nboot\(\);\s*$/, ''));
  env.run(`
    showToast = message => { state.lastToast = message };
    renderGroupOverlay = () => {};
    updateGroupOverlay = () => {};
    state.players = [
      {player_id:'A',provider:'sonos',type:'player',available:true,group_members:[],synced_to:null},
      {player_id:'B',provider:'sonos',type:'player',available:true,group_members:[],synced_to:null}
    ];
    // UI grouping accepts physical Sonos IDs; use the real prefix.
    state.players.forEach(p => p.player_id = 'RINCON_' + p.player_id);
    state.selectedPlayerId = 'RINCON_A';
    state.commandCount = 0;
    api = async () => {state.commandCount++; return {accepted:true,confirmation_timeout_ms:30000}};
  `);
  return env;
}

test('standalone delayed join after nine seconds confirms without duplicate commands', async () => {
  const {run} = standalone();
  run(`refreshState = async () => {
    if (Date.now() >= 9000) {
      state.players[0].group_members=['RINCON_A','RINCON_B'];
      state.players[1].synced_to='RINCON_A';
    }
    return true;
  }`);
  await run(`toggleGroupMember('RINCON_B')`);
  assert.equal(run('state.lastGroupChange.outcome'), 'confirmed');
  assert.equal(run('state.commandCount'), 1);
  assert.equal(run('state.lastToast'), undefined);
});

test('standalone rejected join stays visible and is never retried', async () => {
  const {run} = standalone();
  run(`api=async()=>{state.commandCount++;const e=new Error('not allowed');e.outcome='rejected';throw e};`);
  await run(`toggleGroupMember('RINCON_B')`);
  assert.equal(run('state.lastGroupChange.outcome'), 'rejected');
  assert.equal(run('state.lastToast'), 'not allowed');
  assert.equal(run('state.commandCount'), 1);
});

test('standalone unavailable confirmation never turns stale state into success; late state reconciles', async () => {
  const {run} = standalone();
  run(`state.players[0].group_members=['RINCON_A','RINCON_B'];
    state.players[1].synced_to='RINCON_A';
    refreshState=async()=>false;`);
  await run(`toggleGroupMember('RINCON_B')`); // leave requested; stale joined state remains
  assert.equal(run('state.lastGroupChange.outcome'), 'unknown');
  assert.match(run('state.lastToast'), /outcome unknown/);
  run(`state.players[0].group_members=[];state.players[1].synced_to=null;
    reconcileGroupChange(state.lastGroupChange);`);
  assert.equal(run('state.lastGroupChange.outcome'), 'confirmed');
});

test('standalone coordinator removal follows only observed successor, preserving a user selection change', async () => {
  const {run} = standalone();
  run(`state.players[0].group_members=['RINCON_A','RINCON_B'];
    state.players[1].synced_to='RINCON_A';
    refreshState=async()=>{
      state.players[0].group_members=[];
      state.players[1].synced_to=null;
      state.players[1].group_members=['RINCON_B'];return true;
    };`);
  await run(`toggleGroupMember('RINCON_A')`);
  assert.equal(run('state.selectedPlayerId'), 'RINCON_B');
  assert.equal(run('state.lastGroupChange.outcome'), 'confirmed');
});

function card() {
  const env = environment();
  env.run(fs.readFileSync(path.join(root, 'custom_components/family_music/www/family-music-card.js'),'utf8'));
  env.run(`
    const card=new FamilyMusicCard();
    card._config={config_entry_id:'ma-entry'};
    card._selectedPlayer='media_player.bedroom';
    card._updateNowPlaying=()=>{};card._renderNowOverlays=()=>{};
    card._diagnostics=[];
    card._reportPlaybackDiagnostic=async(...args)=>{card._diagnostics.push(args)};
    card.calls=[];
    card._hass={states:{
      'media_player.bedroom':{state:'idle',attributes:{}},
      'media_player.kitchen':{state:'playing',attributes:{}},
      'media_player.alexis':{state:'playing',attributes:{}}
    },callService:async(...args)=>{card.calls.push(args)}};
    const topology={available:true,leader_id:'A',speakers:[
      {entity_id:'media_player.kitchen',player_id:'A',coordinator:true,member:true,available:true},
      {entity_id:'media_player.bedroom',player_id:'B',coordinator:false,member:true,available:true},
      {entity_id:'media_player.alexis',player_id:'C',coordinator:false,member:true,available:true}
    ]};
    card._ws=async()=>topology;
  `);
  return env;
}

for (const selected of ['media_player.kitchen','media_player.bedroom','media_player.alexis']) {
  test(`HA play/pause resolves ${selected} to the MA coordinator using its actual state`, async () => {
    const {run}=card();
    run(`card._selectedPlayer=${JSON.stringify(selected)}`);
    await run('card._togglePlayback()');
    assert.equal(run('card.calls.length'),1);
    assert.equal(run('card.calls[0][1]'),'media_pause');
    assert.equal(run('card.calls[0][2].entity_id'),'media_player.kitchen');
    run(`card._hass.states['media_player.kitchen'].state='paused'`);
    await run('card._togglePlayback()');
    assert.equal(run('card.calls[1][1]'),'media_play');
    const ids=run(`card._diagnostics.filter(x=>x[0]==='service_start'||x[0]==='service_accepted').map(x=>x[4])`);
    assert.equal(ids[0],ids[1]);
    assert.ok(ids[0]);
  });
}

test('HA unavailable topology and unavailable coordinator fail closed', async () => {
  const {run}=card();
  run('card._ws=async()=>{throw new Error("topology offline")}');
  await run('card._togglePlayback()');
  assert.equal(run('card.calls.length'),0);
  assert.match(run('card._actionMessage'),/topology failed/);
  run(`card._ws=async()=>topology;card._hass.states['media_player.kitchen'].state='unavailable'`);
  await run('card._togglePlayback()');
  assert.equal(run('card.calls.length'),0);
});

test('HA service failure is visible, correlated, and never invokes a fallback', async () => {
  const {run}=card();
  run(`card._hass.callService=async(...args)=>{card.calls.push(args);throw new Error('service rejected')}`);
  await run('card._togglePlayback()');
  assert.equal(run('card.calls.length'),1);
  assert.match(run('card._actionMessage'),/service failed: service rejected/);
  assert.equal(run('card._optimisticPlayback'),null);
  assert.equal(run(`card._diagnostics.at(-1)[0]`),'service_error');
});

test('HA repeated taps cannot duplicate an in-flight command', async () => {
  const {run}=card();
  await run('Promise.all([card._togglePlayback(),card._togglePlayback()])');
  assert.equal(run('card.calls.length'),1);
});

test('HA permanent MA groups retain their valid destination without Sonos topology lookup', async () => {
  const {run}=card();
  run(`card._hass.states['media_player.bedroom']={state:'playing',attributes:{mass_player_type:'group'}};
    card._ws=async()=>{throw new Error('must not query physical topology')}`);
  await run('card._togglePlayback()');
  assert.equal(run('card.calls[0][2].entity_id'),'media_player.bedroom');
});

test('HA delayed grouping confirms after old 1.8-second window; missing topology never confirms leave', async () => {
  const {run}=card();
  run(`card._loadGroupTopology=async()=>Date.now()<9000?null:topology;
    card._pendingGroupChange={anchorEntityId:'media_player.kitchen',until:30000};`);
  assert.equal(await run(`card._waitForDynamicGroupConfirmation('B','join')`),true);
  run(`clock.now=0;card._loadGroupTopology=async()=>null;
    card._pendingGroupChange={anchorEntityId:'media_player.kitchen',until:30000};`);
  assert.equal(await run(`card._waitForDynamicGroupConfirmation('B','leave')`),false);
});

test('HA selection changed during topology resolution sends no command', async () => {
  const {run}=card();
  run(`card._ws=async()=>{card._selectedPlayer='media_player.kitchen';return topology}`);
  await run('card._togglePlayback()');
  assert.equal(run('card.calls.length'),0);
});

test('HA diagnostic command failure is observable and cannot interrupt playback', async () => {
  const {run}=card();
  run(`card._reportPlaybackDiagnostic=FamilyMusicCard.prototype._reportPlaybackDiagnostic;
    card._ws=async(type)=>{if(type==='family_music/client_diagnostic')throw new Error('unknown_command');return topology}`);
  await run('card._togglePlayback()');
  assert.equal(run('card.calls.length'),1);
  assert.match(run('card._diagnosticStatus'),/unavailable; local trace retained/);
});

function stateUI() {
  const env = standalone();
  env.run(`
    const nodes = new Map();
    document.querySelector = selector => {
      if (!nodes.has(selector)) nodes.set(selector, {textContent:'', value:0, dataset:{},
        listeners:{},addEventListener(type,handler){this.listeners[type]=handler},
        classList:{add(){},remove(){},toggle(){}},setAttribute(){},removeAttribute(){},
        getAttribute(){return ''},querySelector(){return null},querySelectorAll(){return []}});
      return nodes.get(selector);
    };
    renderPlayerSelect=()=>{}; updateDestinationActivity=()=>{}; refreshNativeModes=async()=>{};
    state.players[0].state='paused';state.players[0].volume_level=10;
    state.queues=[{queue_id:'RINCON_A',state:'playing',current_item:{name:'Old queue'}}];
  `);
  return env;
}

test('stale playing queue cannot override paused player icon or toggle; unavailable disables control', () => {
  const {run} = stateUI();
  run('renderNow()');
  assert.equal(run('$("#playPause").textContent'), '▶');
  assert.equal(run('destinationIsPlaying(selectedPlayer())'), false);
  run(`state.players[0].state='playing';state.queues[0].state='paused';renderNow()`);
  assert.equal(run('$("#playPause").textContent'), '❚❚');
  run(`state.players[0].state='unavailable';renderNow()`);
  assert.equal(run('$("#playPause").disabled'), true);
});

test('group member follows only reciprocal coordinator observation; permanent MA group keeps own state', () => {
  const {run} = stateUI();
  run(`state.players[0].synced_to='RINCON_B';state.players[1].state='playing'`);
  assert.equal(run('observedPlayback()'), null);
  run(`state.players[1].group_members=['RINCON_A','RINCON_B']`);
  assert.equal(run('observedPlayback()'), 'playing');
  run(`state.players[0].type='group';state.players[0].state='paused'`);
  assert.equal(run('observedPlayback()'), 'paused');
});

test('overlapping polls share one read; post-command wait gets a fresh coalesced successor', async () => {
  const {run} = stateUI();
  run(`let reads=0;let release;
    api=()=>{reads++;return new Promise(resolve=>{release=()=>resolve({players:state.players,queues:[]})})};
    const first=refreshState();const poll=refreshState();
    const after=refreshState({afterCurrent:true});const after2=refreshState({afterCurrent:true});`);
  assert.equal(run('reads'), 1);
  run('release()');
  await run('first');
  assert.equal(run('reads'), 2);
  run('release()');
  await run('Promise.all([poll,after,after2])');
  assert.equal(run('reads'), 2);
});

test('delayed pause propagates without optimistic icon, duplicate commands or stale queue override', async () => {
  const {run} = stateUI();
  run(`state.players[0].state='playing';wire();renderNow();let reads=0;let mutations=0;
    api=async path=>{
      if(path==='/api/transport'){mutations++;return {accepted:true}}
      reads++;return {players:[{...state.players[0],state:reads>=3?'paused':'playing'}],queues:state.queues};
    };
    const pause=$('#playPause').listeners.click({currentTarget:$('#playPause')});
    const duplicate=$('#playPause').listeners.click({currentTarget:$('#playPause')});`);
  assert.equal(run('$("#playPause").textContent'), '❚❚'); // still the observed state
  await run('Promise.all([pause,duplicate])');
  assert.equal(run('mutations'), 1);
  assert.equal(run('reads'), 3);
  assert.equal(run('$("#playPause").textContent'), '▶');
  run(`api=async path=>path==='/api/transport'?(mutations++,{}):({players:[{...state.players[0],state:'playing'}],queues:[]})`);
  await run(`transport('play',$('#playPause'))`);
  assert.equal(run('mutations'), 2);
  assert.equal(run('$("#playPause").textContent'), '❚❚');
});

test('unconfirmed accepted transport is bounded, remains observed, and is visibly unknown', async () => {
  const {run} = stateUI();
  run(`let reads=0;api=async path=>path==='/api/transport'?{}:(reads++,{players:state.players,queues:state.queues})`);
  await run(`transport('play',$('#playPause'))`);
  assert.ok(run('reads') <= 7);
  assert.equal(run('observedPlayback()'), 'paused');
  assert.match(run('state.lastToast'), /not yet confirmed/);
  assert.equal(run('state.transportPending'), false);
});

test('failed or malformed observations cannot confirm commands or leave transport enabled', async () => {
  for (const expression of [`throw new Error('offline')`, 'return {}']) {
    const {run} = stateUI();
    run(`api=async()=>{${expression}}`);
    assert.equal(await run('refreshState()'), false);
    assert.equal(run('observedPlayback()'), null);
    assert.equal(run('$("#playPause").disabled'), true);
  }
});

test('external volume refresh updates focused slider and label; dragging alone protects input', async () => {
  const {run} = stateUI();
  run(`document.activeElement=$('#volume');
    api=async()=>({players:[{...state.players[0],volume_level:27}],queues:[]})`);
  await run('refreshState()');
  assert.equal(run('$("#volume").value'), 27);
  assert.equal(run('$("#volumeValue").textContent'), 27);
  run(`state.volumeDragging=true;state.players[0].volume_level=30;renderNow()`);
  assert.equal(run('$("#volume").value'), 27);
  run('state.volumeDragging=false;renderNow()');
  assert.equal(run('$("#volume").value'), 30);
});

test('local volume acceptance is not observation; bounded reads display eventual actual value', async () => {
  const {run} = stateUI();
  run(`let reads=0;let writes=0;
    api=async path=>path==='/api/volume'?(writes++,{}):
      (reads++,{players:[{...state.players[0],volume_level:reads>=3?25:10}],queues:[]});
    setVolume(25,true);`);
  // Drain the asynchronous writer and its finite reconciliation, without real clocks.
  for(let i=0;i<30;i++) await Promise.resolve();
  assert.equal(run('writes'), 1);
  assert.equal(run('state.pendingVolume'), null);
  assert.equal(run('$("#volume").value'), 25);
  assert.equal(run('reads'), 3);
});

test('transport rejection stays visible, releases the gate and never infers new playback', async () => {
  const {run} = stateUI();
  run(`api=async()=>{throw new Error('service failed')};renderNow()`);
  await run(`transport('play',$('#playPause'))`);
  assert.match(run('state.lastToast'), /service failed/);
  assert.equal(run('state.transportPending'), false);
  assert.equal(run('observedPlayback()'), 'paused');
});

test('selection change during reconciliation cannot confirm another destination', async () => {
  const {run} = stateUI();
  run(`api=async()=>{state.selectedPlayerId='RINCON_B';return {players:state.players,queues:[]}}`);
  await run(`reconcileState('transport','RINCON_A',()=>true)`);
  assert.equal(run(`state.actionTrace.some(e=>e.phase==='command_observed')`), false);
  assert.equal(run('state.reconciliations.size'), 0);
});

test('a hung state request is aborted, releases single-flight, and can recover', async () => {
  const {run, timers} = stateUI();
  run(`api=async(path,{signal})=>new Promise((resolve,reject)=>{
    signal.addEventListener('abort',()=>reject(new Error('read aborted')));
  });const hung=refreshState();`);
  assert.equal(timers.size, 1);
  for(const callback of timers.values()) callback();
  assert.equal(await run('hung'), false);
  assert.equal(run('state.refreshPromise'), null);
  assert.equal(run('state.stateAvailable'), false);
  run('api=async()=>({players:state.players,queues:[]})');
  assert.equal(await run('refreshState()'), true);
  assert.equal(run('observedPlayback()'), 'paused');
});

test('failed volume write clears intent without starting accepted-command reconciliation', async () => {
  const {run} = stateUI();
  run(`let reads=0;api=async path=>{
    if(path==='/api/volume') throw new Error('volume rejected');
    reads++;return {players:state.players,queues:[]};
  };setVolume(50,true);`);
  for(let i=0;i<20;i++) await Promise.resolve();
  assert.equal(run('reads'), 0);
  assert.equal(run('state.pendingVolume'), null);
  assert.equal(run('$("#volume").value'), 10);
  assert.match(run('state.lastToast'), /volume rejected/);
});

test('pointer release preserves final slider intent until change commits it', () => {
  const {run} = stateUI();
  run(`wire();renderNow();api=(path,options)=>{state.writtenVolume=JSON.parse(options.body).level;return new Promise(()=>{})};
    const slider=$('#volume');slider.listeners.pointerdown();slider.value=25;
    slider.listeners.input({target:slider});
    state.pendingVolume=null;renderNow(); // write has settled but observation is still 10
    slider.listeners.pointerup();
    slider.listeners.change({target:slider});`);
  assert.equal(run('$("#volume").value'), 25);
  assert.equal(run("state.writtenVolume"), 25);
});

test('favorites profile separates unique Spotify instances and retains shared items', () => {
  const {run} = standalone();
  run(`state.favoritesResults = {
    playlists: [
      {name:'David only',uri:'library://playlist/23',provider_instances:['spotify--Q5Eakxzw']},
      {name:'Kaelah only',uri:'library://playlist/81',provider_instances:['spotify--ooVGVwHn']},
      {name:'Shared',uri:'library://playlist/116',provider_instances:['spotify--Q5Eakxzw','spotify--ooVGVwHn']},
      {name:'Unknown',provider_instances:[]},
      {name:'Apple',provider_instances:['apple_music--x']}
    ], sonos_favorites:[{name:'Native Sonos',sonos_favorite:true}]
  }`);
  assert.deepEqual(Array.from(run("filterFavoriteProfile(state.favoritesResults,'david').playlists"), x=>x.name),
    ['David only']);
  assert.deepEqual(Array.from(run("filterFavoriteProfile(state.favoritesResults,'kaelah').playlists"), x=>x.name),
    ['Kaelah only','Shared']);
  assert.equal(run("filterFavoriteProfile(state.favoritesResults,'david').sonos_favorites.length"), 1);
  assert.equal(run("filterFavoriteProfile(state.favoritesResults,'all').playlists.length"), 5);
  assert.equal(run("filterFavoriteProfile(state.favoritesResults,'all').sonos_favorites.length"), 1);
  assert.equal(run("filterFavoriteProfile(state.favoritesResults,'invalid').playlists.length"), 5);
});

test('David Spotify screenshot playlist IDs remain the only David playlists', () => {
  const {run} = standalone();
  run(`state.favoritesResults = {playlists: Array.from({length:120},(_,i)=>({name:String(i),uri:'library://playlist/'+i,provider_instances:['spotify--Q5Eakxzw','spotify--ooVGVwHn']}))}`);
  assert.deepEqual(Array.from(run("filterFavoriteProfile(state.favoritesResults,'david').playlists"), x=>x.uri),
    ['library://playlist/19','library://playlist/21','library://playlist/22','library://playlist/23','library://playlist/25','library://playlist/27']);
});

test('Apple Music favorites belong to David, not Kaelah, even with cross-provider mapping', () => {
  const {run} = standalone();
  run(`state.favoritesResults = {albums:[{name:'=',providers:['apple_music','spotify'],provider_instances:['apple_music--qpuX24cG','spotify--ooVGVwHn']}],tracks:[{name:'Hush Little Baby',providers:['apple_music'],provider_instances:['apple_music--qpuX24cG']}],playlists:[{name:'Apple playlist',providers:['apple_music'],provider_instances:['apple_music--qpuX24cG']}]}`);
  const apple = "filterFavoriteProvider(state.favoritesResults,'apple')";
  assert.equal(run(`filterFavoriteProfile(${apple},'all','apple').albums.length`), 1);
  assert.equal(run(`filterFavoriteProfile(${apple},'david','apple').albums.length`), 1);
  assert.equal(run(`filterFavoriteProfile(${apple},'david','apple').tracks.length`), 1);
  assert.equal(run(`filterFavoriteProfile(${apple},'kaelah','apple').albums.length`), 0);
  assert.equal(run(`filterFavoriteProfile(${apple},'kaelah','apple').playlists.length`), 0);
});

test('David All combines Apple Music albums, Spotify playlists and native Sonos favorites', () => {
  const {run} = standalone();
  run(`state.favoritesResults = {
    albums:[{name:'Lullabies',providers:['apple_music'],provider_instances:['apple_music--x']}],
    playlists:[{name:'Beast Mode',uri:'library://playlist/23',providers:['spotify'],provider_instances:['spotify--Q5Eakxzw']},
      {name:'Kaelah',uri:'library://playlist/81',providers:['spotify'],provider_instances:['spotify--ooVGVwHn']}],
    sonos_favorites:[{name:'Sleeping Baby',sonos_favorite:true}]
  }`);
  assert.deepEqual(Array.from(run("filterFavoriteProfile(state.favoritesResults,'david','all').albums"), x=>x.name), ['Lullabies']);
  assert.deepEqual(Array.from(run("filterFavoriteProfile(state.favoritesResults,'david','all').playlists"), x=>x.name), ['Beast Mode']);
  assert.deepEqual(Array.from(run("filterFavoriteProfile(state.favoritesResults,'david','all').sonos_favorites"), x=>x.name), ['Sleeping Baby']);
  assert.equal(run("filterFavoriteProfile(state.favoritesResults,'kaelah','all').albums.length"), 0);
  assert.equal(run("filterFavoriteProfile(state.favoritesResults,'kaelah','all').sonos_favorites.length"), 0);
});

test('Whole House deduplicates synchronized Sonos members and collapses idle rooms', () => {
  const {run} = standalone();
  run(`state.players = [
    {player_id:'RINCON_A',name:'Kitchen',provider:'sonos',type:'player',available:true,state:'playing',
      group_members:['RINCON_A','RINCON_B'],current_media:{name:'Song A'}},
    {player_id:'RINCON_B',name:'Living Room',provider:'sonos',type:'player',available:true,
      state:'playing',synced_to:'RINCON_A'},
    {player_id:'RINCON_C',name:'Bedroom',provider:'sonos',type:'player',available:true,state:'idle'},
  ];state.stateAvailable=true`);
  assert.equal(run('wholeHouseSessions().active.length'), 1);
  assert.equal(run('wholeHouseSessions().idle.length'), 1);
  assert.equal(run('wholeHouseSessions().active[0].id'), 'RINCON_A');
  assert.equal(run('wholeHouseSessions().active[0].label'), 'Kitchen + Living Room');
  assert.equal(run('state.commandCount'), 0);
});

test('Whole House excludes unconfirmed synced members rather than claiming group ownership', () => {
  const {run} = standalone();
  run(`state.players = [
    {player_id:'RINCON_A',name:'Kitchen',provider:'sonos',type:'player',available:true,state:'playing',
      group_members:['RINCON_A']},
    {player_id:'RINCON_B',name:'Living',provider:'sonos',type:'player',available:true,state:'playing',synced_to:'RINCON_A'}
  ];state.stateAvailable=true`);
  assert.equal(run('wholeHouseSessions().active.length'), 1);
  assert.equal(run('wholeHouseSessions().active[0].label'), 'Kitchen');
  assert.equal(run('state.commandCount'), 0);
});

test('Whole House shows active permanent MA group once instead of duplicate Sonos rooms', () => {
  const {run} = standalone();
  run(`state.players = [
    {player_id:'syncgroup_main',name:'Main Area',provider:'sync_group',type:'group',
      available:true,state:'playing',group_members:['RINCON_A','RINCON_B']},
    {player_id:'RINCON_A',name:'Kitchen',provider:'sonos',type:'player',available:true,state:'playing'},
    {player_id:'RINCON_B',name:'Living',provider:'sonos',type:'player',available:true,state:'playing'},
    {player_id:'syncgroup_party',name:'Party',provider:'sync_group',type:'group',
      available:true,state:'idle',group_members:['RINCON_A','RINCON_B']}
  ];state.stateAvailable=true`);
  assert.equal(run('wholeHouseSessions().active.length'), 1);
  assert.equal(run('wholeHouseSessions().active[0].id'), 'syncgroup_main');
  assert.equal(run('wholeHouseSessions().idle.length'), 0);
});

test('standalone search artist matching is insensitive to articles and accents', () => {
  const {run} = standalone();
  assert.equal(run("searchArtistKey('The Eagles')"), run("searchArtistKey('Eagles')"));
  assert.equal(run("searchArtistKey('Beyoncé')"), run("searchArtistKey('Beyonce')"));
  assert.notEqual(run("searchArtistKey('Eagles')"), run("searchArtistKey('Eagles of Death Metal')"));
  assert.equal(run("state.searchType"), "all");
});


test('search recording source choices preserve original URIs and escape labels', () => {
  const {run} = standalone();
  const markup = run(`searchItemMarkup({uri:'apple_music://track/1',name:'Hotel California',version:'Live On MTV, 1994',search_sources:[{uri:'apple_music://track/1',album:{name:'<Live>'}},{uri:'spotify--account://track/2'}]},true)`);
  assert.match(markup,/2 matching sources/);
  assert.match(markup,/spotify--account:\/\/track\/2/);
  assert.match(markup,/Apple Music · &lt;Live&gt;/);
  assert.match(markup,/Live On MTV, 1994/);
});


test('search cancellation aborts obsolete requests and advances request identity', () => {
  const {run} = standalone();
  run('state.searchController = new AbortController(); state.oldController = state.searchController; state.searchRequestId = 3; cancelSearch()');
  assert.equal(run('state.oldController.signal.aborted'),true);
  assert.equal(run('state.searchController'),null);
  assert.equal(run('state.searchRequestId'),4);
});


test('typing previews library only and explicit search progressively replaces preview', async () => {
  const {run} = standalone();
  run(`
    state.view = "search";
    $("#searchInput").value = "Eagles";
    state.searchCalls = [];
    state.rendered = [];
    showSearchResults = () => state.rendered.push(state.searchResults);
    api = async (path) => {
      state.searchCalls.push(path);
      if (path.includes("stage=library")) return {artists:[{name:"Library"}],search_meta:{stage:"library"}};
      return new Promise(resolve => {state.finishFull = resolve});
    };
  `);
  await run('runSearch({previewOnly:true})');
  assert.equal(run('state.searchCalls.length'),1);
  assert.match(run('state.searchCalls[0]'),/stage=library/);
  assert.equal(run('state.rendered[0].search_meta.full_pending'),false);
  const full = run('runSearch()');
  await Promise.resolve();
  assert.equal(run('state.searchCalls.length'),3);
  assert.equal(run('state.rendered.at(-1).search_meta.full_pending'),true);
  run('state.finishFull({artists:[{name:"Full"}],search_meta:{stage:"full"}})');
  await full;
  assert.equal(run('state.rendered.at(-1).artists[0].name'),"Full");
});

test('late preview cannot overwrite full search and failed full retains preview', async () => {
  const {run} = standalone();
  run(`
    $("#searchInput").value = "Eagles";
    state.rendered = [];
    showSearchResults = () => state.rendered.push(state.searchResults);
    api = async path => path.includes("stage=library")
      ? new Promise(resolve => {state.finishPreview=resolve})
      : {artists:[{name:"Full"}],search_meta:{stage:"full"}};
  `);
  await run('runSearch()');
  run('state.finishPreview({artists:[{name:"Late"}],search_meta:{stage:"library"}})');
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(run('state.rendered.length'),1);
  assert.equal(run('state.rendered[0].artists[0].name'),"Full");
  run(`api = async path => {
    if (path.includes("stage=library")) return {artists:[{name:"Local"}]};
    throw new Error("catalog unavailable");
  }`);
  await run('runSearch()');
  assert.equal(run('state.rendered.at(-1).artists[0].name'),"Local");
  assert.equal(run('state.rendered.at(-1).search_meta.full_failed'),true);
});

test('classic search and short inputs never issue library previews', async () => {
  const {run} = standalone();
  run(`$("#searchInput").value="Ea";state.searchCalls=[];
    api=async path=>{state.searchCalls.push(path);return {}};
    showSearchResults=()=>{};
  `);
  await run('runSearch()');
  assert.equal(run('state.searchCalls.length'),1);
  run('state.searchEngine="legacy";$("#searchInput").value="Eagles"');
  await run('runSearch()');
  assert.equal(run('state.searchCalls.length'),2);
  assert.equal(run('state.searchCalls.some(path=>path.includes("stage=library"))'),false);
});


test('correction label escapes names and only active result may initiate a search', () => {
  const {run} = standalone();
  const markup = run(`searchCorrectionMarkup({suggested_query:"A < B"})`);
  assert.match(markup,/A &lt; B/);
  run(`state.searchResults={suggested_query:"Fleetwood Mac"};
    state.searchType="albums";state.artistFilter="Old";
    state.searchCalls=0;syncSearchType=()=>{};
    runSearch=()=>{state.searchCalls++};
    applySearchCorrection({suggested_query:"Stale"});
  `);
  assert.equal(run('state.searchCalls'),0);
  run('applySearchCorrection(state.searchResults)');
  assert.equal(run('$("#searchInput").value'),"Fleetwood Mac");
  assert.equal(run('state.searchType'),"all");
  assert.equal(run('state.artistFilter'),null);
  assert.equal(run('state.searchCalls'),1);
});

test('shareable URI input never schedules a library preview', () => {
  const {run} = standalone();
  run(`$("#searchInput").value="https://open.spotify.com/track/example";scheduleSearchPreview()`);
  assert.equal(run('state.searchPreviewTimer'),null);
});


test('search personalization is opt-in, profile-scoped and bounded', () => {
  const {run} = standalone();
  run(`const prefsStorage=new Map();
    localStorage.getItem=k=>prefsStorage.get(k)||null;
    localStorage.setItem=(k,v)=>prefsStorage.set(k,v);
    state.searchProfile="david";state.searchPreferenceEpoch=1;
    state.prefItem={uri:"spotify://track/1",artists:[{uri:"spotify://artist/1"}]};
    recordSearchPreference("david",1,state.prefItem);
  `);
  assert.equal(run('prefsStorage.size'),0);
  run('writeSearchPreferences("david",{enabled:true,entries:[]});recordSearchPreference("david",1,state.prefItem)');
  assert.equal(run('readSearchPreferences("david").entries.length'),2);
  assert.equal(run('readSearchPreferences("kaelah").enabled'),false);
  run('state.searchProfile="kaelah";recordSearchPreference("david",1,state.prefItem)');
  assert.equal(run('readSearchPreferences("david").entries[0][1]'),1);
  run('state.searchProfile="david";state.searchPreferenceEpoch=2;recordSearchPreference("david",1,state.prefItem)');
  assert.equal(run('readSearchPreferences("david").entries[0][1]'),1);
  run(`for(let i=0;i<60;i++) recordSearchPreference("david",2,{uri:"spotify://track/"+i});`);
  assert.equal(run('readSearchPreferences("david").entries.length'),48);
  assert.equal(run('writeSearchPreferences("all",{enabled:true,entries:[]})'),false);
});

test('personalization only reorders equal relevant groups and never moves Top Result', () => {
  const {run} = standalone();
  run(`const tieItems=[
    {uri:"spotify://track/top",search_relevance:120},
    {uri:"spotify://track/a",search_relevance:100},
    {uri:"spotify://track/b",search_relevance:100},
    {uri:"spotify://track/weak",search_relevance:60}
  ];const pref={enabled:true,entries:[["spotify://track/b",4],["spotify://track/weak",10]]};
  const ranked=personalizeSearchItems(tieItems,"tracks",tieItems[0].uri,pref);`);
  assert.equal(run('ranked.map(i=>i.uri).join(",")'),"spotify://track/top,spotify://track/b,spotify://track/a,spotify://track/weak");
  assert.equal(run('tieItems[1].uri'),"spotify://track/a");
  assert.equal(run('personalizeSearchItems(tieItems,"artists","",pref)===tieItems'),true);
});


test('search availability describes evidence without claiming successful playback', () => {
  const {run} = standalone();
  assert.equal(run(`searchAvailabilityLabel({uri:"library://album/2066",search_availability:"reported_available"})`),"Playback unverified");
  assert.equal(run(`searchAvailabilityLabel({uri:"spotify://track/1",search_availability:"reported_unavailable"})`),"Marked unavailable");
  assert.equal(run(`searchAvailabilityLabel({uri:"spotify://track/1",search_availability:"reported_available"})`),"");
  const markup = run(`searchItemMarkup({uri:"library://album/2066",name:"Saved Album",search_availability:"reported_available"})`);
  assert.match(markup,/Playback unverified/);
  assert.match(markup,/library:\/\/album\/2066/);
});



test('mobile search tracks visual viewport bounds and cleans up when leaving', () => {
  const {run} = stateUI();
  run(`const styleVars = new Map();
    const rootClasses = new Set();
    document.documentElement.style = {setProperty:(k,v)=>styleVars.set(k,v),
      removeProperty:k=>styleVars.delete(k)};
    document.documentElement.classList = {toggle:(k,v)=>v?rootClasses.add(k):rootClasses.delete(k)};
    document.documentElement.clientHeight = 844;
    window.visualViewport = {height:384,offsetTop:22,scale:1};
    state.view="search";syncSearchViewport();
  `);
  assert.equal(run('styleVars.get("--search-viewport-height")'),"384px");
  assert.equal(run('styleVars.get("--search-viewport-top")'),"22px");
  assert.equal(run('rootClasses.has("search-keyboard-open")'),true);
  run('window.visualViewport.scale=1.5;syncSearchViewport()');
  assert.equal(run('styleVars.size'),0);
  run('window.visualViewport.scale=1;window.visualViewport.height=844;syncSearchViewport()');
  assert.equal(run('rootClasses.has("search-keyboard-open")'),false);
  run('state.view="now";syncSearchViewport()');
  assert.equal(run('styleVars.size'),0);
  assert.equal(run('rootClasses.has("search-view-active")'),false);
});

test('search focus collapses filters and explicit submit dismisses keyboard', async () => {
  const {run} = stateUI();
  run(`wire();
    state.view="search";
    $("#searchOptions").open=true;
    $("#searchScroll").scrollTop=70;
    $("#searchInput").blur=()=>{state.blurs=(state.blurs||0)+1};
    runSearch=async()=>{state.submits=(state.submits||0)+1};
    $("#searchInput").listeners.focus();
  `);
  assert.equal(run('$("#searchOptions").open'),false);
  assert.equal(run('$("#searchScroll").scrollTop'),0);
  assert.equal(run('state.blurs'),undefined);
  run('$("#searchOptions").open=true');
  await run('submitSearch()');
  assert.equal(run('state.blurs'),1);
  assert.equal(run('state.submits'),1);
  assert.equal(run('$("#searchOptions").open'),false);
  run(`state.searchProfile="david";state.provider="spotify";state.searchType="songs";syncSearchScope()`);
  assert.equal(run('$("#searchScope").textContent'),"David · Spotify · Songs");
});


test('progressive stream eligibility is restricted to dual-service ordinary full searches', () => {
  const {run} = standalone();
  run('window.ReadableStream=function(){};window.TextDecoder=function(){}');
  assert.equal(run('progressiveCatalogEligible("Eagles",false)'),true);
  assert.equal(run('progressiveCatalogEligible("Eagles",true)'),false);
  assert.equal(run('progressiveCatalogEligible("https://open.spotify.com/track/1",false)'),false);
  run('state.searchProfile="david"');
  assert.equal(run('progressiveCatalogEligible("Eagles",false)'),true);
  run('state.searchProfile="alexis"');
  assert.equal(run('progressiveCatalogEligible("Eagles",false)'),false);
  run('state.searchProfile="kaelah"');
  assert.equal(run('progressiveCatalogEligible("Eagles",false)'),false);
  run('state.searchProfile="all";state.provider="spotify"');
  assert.equal(run('progressiveCatalogEligible("Eagles",false)'),false);
  run('state.provider="all";state.singleResponseCatalog=true');
  assert.equal(run('progressiveCatalogEligible("Eagles",false)'),false);
});

test('progressive interrupted stream preserves received snapshot, not stale query', async () => {
  const {run} = standalone();
  run(`window.ReadableStream=function(){};window.TextDecoder=function(){};
    $("#searchInput").value="Eagles";
    state.rendered=[];showSearchResults=()=>state.rendered.push(state.searchResults);
    readCatalogStream=async(path,options,onSnapshot)=>{
      onSnapshot({artists:[{name:"Eagles"}],search_meta:{stage:"stream",source_states:{library:"results_returned"}}});
      throw new Error("connection interrupted");
    };
  `);
  await run('runSearch()');
  assert.equal(run('state.rendered.at(-1).artists[0].name'),"Eagles");
  assert.equal(run('state.rendered.at(-1).search_meta.stream_interrupted'),true);
  run(`readCatalogStream=async(path,options,onSnapshot)=>{
      cancelSearch();onSnapshot({artists:[{name:"Stale"}],search_meta:{stage:"stream"}});
      return {artists:[{name:"Stale"}],search_meta:{stage:"full"}};
    };state.rendered=[];`);
  await run('runSearch()');
  assert.equal(run('state.rendered.length'),0);
});


test('settled typing expands local Beatles albums into full catalog without explicit submit', async () => {
  const {run} = standalone();
  run(`state.view="search";$("#searchInput").value="Beatles";
    state.searchCalls=[];state.rendered=[];
    state.manualTimers=new Map();state.timerSeq=0;
    window.setTimeout=(fn,ms)=>{const id=++state.timerSeq;state.manualTimers.set(id,{fn,ms});return id};
    window.clearTimeout=id=>state.manualTimers.delete(id);
    state.fireTimer=async()=>{const [id,t]=state.manualTimers.entries().next().value;state.manualTimers.delete(id);await t.fn()};
    showSearchResults=()=>state.rendered.push(state.searchResults);
    api=async path=>{state.searchCalls.push(path);return {albums:Array.from({length:path.includes("stage=library")?2:40},(_,i)=>({name:"Album "+i})),search_meta:{stage:path.includes("stage=library")?"library":"full"}}};
    scheduleSearchPreview();
  `);
  assert.equal(run('[...state.manualTimers.values()][0].ms'),350);
  await run('state.fireTimer()');
  assert.equal(run('state.searchCalls.length'),1);
  assert.equal(run('state.searchResults.albums.length'),2);
  assert.equal(run('state.searchResults.search_meta.full_pending'),true);
  assert.equal(run('[...state.manualTimers.values()][0].ms'),550);
  await run('state.fireTimer()');
  for(let i=0;i<8;i++) await Promise.resolve();
  assert.equal(run('state.searchCalls.length'),2);
  assert.equal(run('state.searchResults.albums.length'),40);
});

test('a newer query or profile invalidates scheduled catalog expansion', async () => {
  const {run} = standalone();
  run(`state.view="search";$("#searchInput").value="Beatles";state.searchCalls=[];
    state.manualTimers=new Map();state.timerSeq=0;
    window.setTimeout=(fn,ms)=>{const id=++state.timerSeq;state.manualTimers.set(id,{fn,ms});return id};
    window.clearTimeout=id=>state.manualTimers.delete(id);
    showSearchResults=()=>{};
    api=async path=>{state.searchCalls.push(path);return {search_meta:{stage:"library"}}};
    scheduleSearchPreview();
    state.first=[...state.manualTimers.values()][0].fn;
  `);
  await run('state.first()');
  run('state.second=[...state.manualTimers.values()].at(-1).fn;cancelSearch();state.searchProfile="david";state.second()');
  assert.equal(run('state.searchCalls.length'),1);
});

test('explicit submit during identical catalog request does not duplicate dispatch', () => {
  const {run} = standalone();
  run(`$("#searchInput").value="Beatles";
    state.searchController=new AbortController();state.searchFullKey=searchScopeKey();
    state.calls=0;runSearch=()=>state.calls++;
    submitSearch();
  `);
  assert.equal(run('state.calls'),0);
  run('state.searchProfile="david";submitSearch()');
  assert.equal(run('state.calls'),1);
});

test('automatic retry is limited to admission refusals and never upstream errors', async () => {
  const {run} = standalone();
  run(`state.delays=[];waitCatalogAdmission=async ms=>state.delays.push(ms);
    state.attempts=0;state.signal=new AbortController().signal;
    state.load=async()=>{state.attempts++;if(state.attempts<3){const error=new Error("busy");error.status=503;throw error}return "ok"};
  `);
  assert.equal(await run('retryCatalogAdmission(state.load,state.signal,true)'),"ok");
  assert.equal(run('state.attempts'),3);
  assert.equal(run('state.delays.join(",")'),"2000,4000");
  run('state.attempts=0;state.load=async()=>{state.attempts++;throw new Error("provider failure")}');
  await assert.rejects(run('retryCatalogAdmission(state.load,state.signal,true)'),/provider failure/);
  assert.equal(run('state.attempts'),1);
});


test('clear search cancels text retrieval and resets type while retaining family and service', () => {
  const {run} = stateUI();
  run(`state.searchProfile="david";state.provider="spotify";state.searchType="albums";
    state.artistFilter="Eagles";$("#searchInput").value="Eagles";
    state.searchResults={albums:[{name:"Hotel California"}]};
    state.searchController=new AbortController();const oldSearch=state.searchController;
    $("#searchInput").focus=()=>{state.focused=true};
    clearSearchText();`);
  assert.equal(run('$("#searchInput").value'),"");
  assert.equal(run('$("#clearSearch").hidden'),true);
  assert.equal(run('$("#searchBody").innerHTML'),"");
  assert.equal(run('oldSearch.signal.aborted'),true);
  assert.equal(run('state.searchResults'),null);
  assert.equal(run('state.searchType'),"all");
  assert.equal(run('state.searchProfile'),"david");
  assert.equal(run('state.provider'),"spotify");
  assert.equal(run('state.focused'),true);
});

test('closing a review cancels its request and rejects a late detail response', async () => {
  const {run} = stateUI();
  run(`state.view="search";$("#searchInput").value="Eagles";
    state.searchResults={albums:[{name:"Hotel California"}]};
    renderSearchDetail=()=>{state.detailRenders=(state.detailRenders||0)+1};
    globalThis.URLSearchParams=class {constructor(values){state.detailParams=values}toString(){return "fixture"}};
    api=(path,opts)=>{state.detailPath=path;state.detailSignal=opts.signal;
      return new Promise(resolve=>state.finishDetail=resolve)};
    state.playCalls=0;playItem=()=>state.playCalls++;
    const opening=openSearchDetail({uri:"library://album/1",name:"Hotel California"},"albums");`);
  assert.equal(run('state.detailPath'),"/api/search-detail?fixture");
  assert.equal(run('state.playCalls'),0);
  run('closeSearchDetail();state.finishDetail({selected:{uri:"library://album/1"}})');
  await run('opening');
  assert.equal(run('state.detailSignal.aborted'),true);
  assert.equal(run('state.searchDetail'),null);
  assert.equal(run('state.detailRenders'),1);
  assert.equal(run('state.searchResults.albums.length'),1);
  assert.equal(run('$("#searchInput").value'),"Eagles");
});

test('source hint refuses ambiguous domain mappings', () => {
  const {run} = standalone();
  assert.equal(run('detailSourceHint({uri:"apple_music://album/1",provider_instances:["apple_music--qpuX24cG"]})'),"apple_music--qpuX24cG");
  assert.equal(run('detailSourceHint({uri:"apple_music://album/1",provider_instances:["apple_music--qpuX24cG","apple_music--ydAVUe7w"]})'),"");
});

test('relation intent recognizes explicit artist/song patterns only', () => {
  const {run} = standalone();
  const cases = [
    ["Artists like the Eagles","artists","the Eagles"],
    ["Show me artists similar to Fleetwood Mac","artists","Fleetwood Mac"],
    ["Find bands like The Who","artists","The Who"],
    ["similar artists to Beyoncé","artists","Beyoncé"],
    ["songs like Hotel California","tracks","Hotel California"],
    ["Songs similar to Here Comes the Sun","tracks","Here Comes the Sun"],
    ["recommend me tracks like Dreams","tracks","Dreams"],
    ["similar songs to A & B","tracks","A & B"],
    ["artists like","artists",""],
    ["songs similar to","tracks",""],
  ];
  for(const [query,kind,seed] of cases) {
    const result = run("parseRelationIntent("+JSON.stringify(query)+")");
    assert.equal(result.kind,kind,query);
    assert.equal(result.seed,seed,query);
  }
  for(const query of ["Eagles","Songs for a New World","I Like It","music like Eagles",
      "Beatles songs from the 1960s","relaxing acoustic rock","https://open.spotify.com/track/1",
      "artists like "+"x".repeat(161)]) {
    assert.equal(run("parseRelationIntent("+JSON.stringify(query)+")"),null,query);
  }
});

test('relation seed lookup preserves literal input, profile, service and classic rollback', async () => {
  const {run} = standalone();
  run(`state.view="search";state.searchProfile="david";state.provider="apple";
    $("#searchInput").value="Songs like Hotel California";
    state.calls=[];state.rendered=[];
    showRelationSeeds=()=>{};
    showSearchResults=()=>state.rendered.push(state.searchResults);
    api=async path=>{state.calls.push(path);return {tracks:[{name:"Hotel California"}]}};
  `);
  await run('runSearch()');
  assert.equal(run('state.calls.length'),2);
  assert.ok(run('state.calls.every(p=>p.includes("q=Hotel%20California&provider=apple&profile=david&engine=2"))'));
  assert.equal(run('$("#searchInput").value'),"Songs like Hotel California");
  assert.equal(run('state.searchType'),"all");
  run('state.literalSearchQuery=$("#searchInput").value;state.calls=[]');
  await run('runSearch()');
  assert.ok(run('state.calls.every(p=>p.includes("q=Songs%20like%20Hotel%20California"))'));
  run('state.searchEngine="legacy";state.literalSearchQuery=null;state.calls=[]');
  await run('runSearch()');
  assert.equal(run('state.calls.length'),1);
  assert.ok(run('state.calls[0].includes("q=Songs%20like%20Hotel%20California")'));
});

test('incomplete relation is not dispatched, and correction preserves relation intent', async () => {
  const {run} = standalone();
  run(`$("#searchInput").value="artists like";state.calls=0;
    showRelationSeeds=(data,intent)=>state.lastIntent=intent;
    api=async()=>{state.calls++;return {}};
  `);
  await run('runSearch()');
  assert.equal(run('state.calls'),0);
  assert.equal(run('state.lastIntent.seed'),"");
  run(`$("#searchInput").value="Artists like Beatls";
    state.searchResults={suggested_query:"Beatles"};
    syncSearchType=()=>{};runSearch=()=>state.calls++;
    applySearchCorrection(state.searchResults);
  `);
  assert.equal(run('$("#searchInput").value'),"Artists like Beatles");
  assert.equal(run('state.calls'),1);
});

test('relation seed selection uses verified shared anchor and never auto-plays', async () => {
  const {run} = stateUI();
  run(`state.view="search";$("#searchInput").value="Artists like Eagles";
    renderSearchDetail=()=>{};
    globalThis.URLSearchParams=class {constructor(values){state.detailParams=values}toString(){return "fixture"}};
    api=async()=>({selected:{uri:"library://artist/1"},catalog:{uri:"apple_music--fixture://artist/1"}});
    state.playCalls=0;playItem=()=>state.playCalls++;
    loadDiscovery=async(context,catalog)=>{state.discoverySeed=context.discoverySeedUri;state.discoveryCatalog=catalog};
  `);
  await run('openSearchDetail({uri:"library://artist/1",name:"Eagles"},"artists",{discover:true})');
  assert.equal(run('state.discoverySeed'),"library://artist/1");
  assert.equal(run('state.discoveryCatalog'),"");
  assert.equal(run('state.playCalls'),0);
});

test('relation scope changes reject late seed responses', async () => {
  const {run} = standalone();
  run(`state.view="search";$("#searchInput").value="Artists like Eagles";
    showRelationSeeds=()=>{};state.rendered=[];showSearchResults=()=>state.rendered.push(state.searchResults);
    api=async path=>path.includes("stage=library")?{artists:[]}:
      new Promise(resolve=>{state.finishSeed=resolve});
  `);
  const pending=run('runSearch()');
  await Promise.resolve();
  run('state.searchProfile="david";state.finishSeed({artists:[{name:"Old scope"}]})');
  await pending;
  assert.ok(run('state.rendered.every(x=>!x.artists.some(a=>a.name==="Old scope"))'));
});

test('era intent supports exact release years and decades without guessing song dates', () => {
  const {run} = standalone();
  const cases = [
    ["Eagles albums from the 1970s","Eagles",1970,1979],
    ["Eagles albums from the 70s","Eagles",1970,1979],
    ["Albums by Eagles from the seventies","Eagles",1970,1979],
    ["Show me albums by The Beatles released in 1969","The Beatles",1969,1969],
    ["1960s albums by The Beatles","The Beatles",1960,1969],
    ["Fleetwood Mac albums in 1977","Fleetwood Mac",1977,1977],
    ["Find albums by Beyoncé from the 2010s","Beyoncé",2010,2019],
  ];
  for (const [query,seed,from,to] of cases) {
    const result=run("parseEraIntent("+JSON.stringify(query)+")");
    assert.equal(result.kind,"artists",query);
    assert.equal(result.seed,seed,query);
    assert.equal(result.era.from,from,query);
    assert.equal(result.era.to,to,query);
  }
  for(const query of ["Beatles songs from the 1960s","Eagles albums from 1975s",
      "albums from 1970s","1970s rock","Eagles albums from 1970 to 1975",
      "Hotel California","Eagles albums from 75s","1970s albums by"]) {
    assert.equal(run("parseEraIntent("+JSON.stringify(query)+")"),null,query);
  }
});

test('era search requests only the artist seed; original query and correction preserve year', async () => {
  const {run} = standalone();
  run(`state.view="search";state.searchProfile="david";state.provider="apple";
    $("#searchInput").value="Eagls albums from the 1970s";
    state.calls=[];showRelationSeeds=()=>{};showSearchResults=()=>{};
    api=async path=>{state.calls.push(path);return {artists:[{name:"Eagles"}]}};
  `);
  await run('runSearch()');
  assert.equal(run('state.calls.length'),2);
  assert.ok(run('state.calls.every(p=>p.includes("q=Eagls&provider=apple&profile=david&engine=2"))'));
  assert.equal(run('$("#searchInput").value'),"Eagls albums from the 1970s");
  run(`state.searchResults={suggested_query:"Eagles"};syncSearchType=()=>{};
    runSearch=()=>{};applySearchCorrection(state.searchResults)`);
  assert.equal(run('$("#searchInput").value'),"Eagles albums from 1970s");
  run('state.literalSearchQuery=$("#searchInput").value');
  assert.equal(run('activeRelationIntent()'),null);
  run('state.literalSearchQuery=null;state.searchEngine="legacy"');
  assert.equal(run('activeRelationIntent()'),null);
});

test('era review carries exact range and fails closed on an older response', async () => {
  const {run} = stateUI();
  run(`state.view="search";$("#searchInput").value="Eagles albums from 1970s";
    renderSearchDetail=()=>{};
    globalThis.URLSearchParams=class {
      constructor(values){state.detailParams=values}
      set(k,v){state.detailParams[k]=v}
      toString(){return "fixture"}
    };
    api=async()=>({selected:{uri:"library://artist/1"},catalog:null});
    state.playCalls=0;playItem=()=>state.playCalls++;
    state.discoveryCalls=0;loadDiscovery=()=>state.discoveryCalls++;
  `);
  await run('openSearchDetail({uri:"library://artist/1"},"artists",{era:{from:1970,to:1979}})');
  assert.equal(run('state.detailParams.era'),"1970-1979");
  assert.equal(run('state.searchDetail.data'),null);
  assert.match(run('state.searchDetail.error'),/Release-year results unavailable/);
  run('api=async()=>({selected:{uri:"library://artist/1"},catalog:null,era:{from:1970,to:1979,choose_source:true}})');
  await run('openSearchDetail({uri:"library://artist/1"},"artists",{era:{from:1970,to:1979}})');
  assert.equal(run('state.searchDetail.data.era.choose_source'),true);
  assert.equal(run('state.playCalls'),0);
  assert.equal(run('state.discoveryCalls'),0);
});

test('genre intent recognizes explicit and common style phrases without guessing mood', () => {
  const {run} = standalone();
  for(const [query,seed,kind,from,to] of [
    ["classic rock from the 1970s","classic rock","albums",1970,1979],
    ["Acoustic folk music","Acoustic folk","tracks",null,null],
    ["genre: bebop","bebop","tracks",null,null],
    ["Show me jazz albums in 1959","jazz","albums",1959,1959],
    ["genre: blues artists","blues","artists",null,null],
  ]) {
    const d=run("parseGenreIntent("+JSON.stringify(query)+")");
    assert.equal(d.seed,seed,query);assert.equal(d.kind,kind,query);
    assert.equal(d.era?.from??null,from,query);assert.equal(d.era?.to??null,to,query);
  }
  for(const query of ["Rock","Jazz","Hotel California","Eagles albums from the 1970s",
      "relaxing jazz for dinner","songs like Dreams","rock songs from 1970s","rock from 1975s"]) {
    assert.equal(run("parseGenreIntent("+JSON.stringify(query)+")"),null,query);
  }
  assert.equal(run('parseGenreIntent("genre:").seed'),"");
});

test('genre lookup is one bounded request and requires explicit genre selection', async () => {
  const {run} = standalone();
  run(`state.view="search";$("#searchInput").value="classic rock from the 1970s";
    state.requests=[];showGenreResults=()=>{};
    globalThis.URLSearchParams=class {
      constructor(values){this.values=values}
      toString(){return JSON.stringify(this.values)}
    };
    api=async path=>{
      const params=JSON.parse(path.split("?")[1]);state.requests.push(params);
      return {scope:"shared_library",query:params.q,kind:params.kind,era_range:params.era,
        profile:params.profile,provider:params.provider,sources:[],source:null,
        status:params.genre?"returned":"choose_genre",choices:[{id:"12",name:"Classic Rock"}],
        selected:params.genre?{id:"12",name:"Classic Rock"}:null,
        items:params.genre?[{uri:"library://album/1"}]:[]};
    };
  `);
  await run('runSearch()');
  assert.equal(run('state.requests.length'),1);
  assert.equal(run('state.requests[0].q'),"classic rock");
  assert.equal(run('state.requests[0].genre'),"");
  assert.equal(run('state.requests[0].era'),"1970-1979");
  assert.equal(run('state.searchResults.items.length'),0);
  await run('runGenreSearch(activeGenreIntent(),"12")');
  assert.equal(run('state.requests.length'),2);
  assert.equal(run('state.searchResults.items[0].uri'),"library://album/1");
  assert.equal(run('$("#searchInput").value'),"classic rock from the 1970s");
});

test('genre scope refusal, literal rollback and stale responses preserve existing boundaries', async () => {
  const {run} = standalone();
  run(`state.view="search";$("#searchInput").value="genre: jazz";
    state.searchProfile="david";state.calls=0;showGenreResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    api=async()=>{state.calls++;return {scope:"shared_library",query:"jazz",kind:"tracks",
      era_range:"",profile:"david",provider:"all",sources:[{id:"apple_music--fixture"}],
      source:null,choices:[],selected:null,items:[],status:"choose_source"}};
  `);
  await run('runSearch()');
  assert.equal(run('state.calls'),1);
  assert.equal(run('state.searchResults.status'),"choose_source");
  assert.equal(run('state.searchProfile'),"david");
  run('state.literalSearchQuery=$("#searchInput").value');
  assert.equal(run('activeGenreIntent()'),null);
  run('state.literalSearchQuery=null;state.searchEngine="legacy"');
  assert.equal(run('activeGenreIntent()'),null);
  run(`state.searchEngine="2";state.searchProfile="all";
    globalThis.URLSearchParams=class {constructor(v){}toString(){return "fixture"}};
    api=()=>new Promise(resolve=>{state.finishGenre=resolve});
  `);
  const pending=run('runSearch()');
  run('state.searchProfile="david";state.finishGenre({scope:"shared_library",query:"jazz",kind:"tracks",era_range:"",choices:[],items:[],status:"returned"})');
  await pending;
  assert.notEqual(run('state.searchResults.status'),"returned");
});

test('genre search does not accept unverified or old-origin responses', async () => {
  const {run} = standalone();
  run(`state.view="search";$("#searchInput").value="genre: jazz";
    showGenreResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){}toString(){return "fixture"}};
    api=async()=>({scope:"shared_library",query:"jazz",kind:"tracks",era_range:"",
      choices:[],selected:{id:"99"},items:[{uri:"library://track/1"}],status:"returned"});
  `);
  await run('runSearch()');
  assert.equal(run('state.searchResults.status'),"request_failed");
  assert.equal(run('state.searchResults.items.length'),0);
});

test('curated intent recognizes narrow mood and occasion requests', () => {
  const {run}=standalone();
  for(const [query,seed,mode] of [
    ["relaxing jazz for dinner","relaxing jazz for dinner","context"],
    ["upbeat music for a party","upbeat music for a party","context"],
    ["music appropriate for bedtime","music appropriate for bedtime","context"],
    ["Show me chill music","chill music","context"],
    ["mellow rock for a road trip","mellow rock for a road trip","context"],
    ["energetic hip-hop for working out","energetic hip-hop for working out","context"],
    ["chill acoustic rock","chill acoustic rock","context"],
    ["genres & moods","","categories"],
    ["recommended stations","","stations"],
    ["discover: acoustic rock","acoustic rock","context"],
  ]) {
    const result=run("parseCuratedIntent("+JSON.stringify(query)+")");
    assert.equal(result.seed,seed,query);assert.equal(result.mode,mode,query);
  }
  for(const query of ["Dreams","songs like Dreams","jazz albums","classic rock from the 1970s",
      "Music for Airports","Songs for a New World","Eagles albums from 1970s"]) {
    assert.equal(run("parseCuratedIntent("+JSON.stringify(query)+")"),null,query);
  }
});

test('curated intent requests source choices without selecting accounts or starting playback',async()=>{
  const {run}=standalone();
  run(`state.view="search";state.searchProfile="david";$("#searchInput").value="relaxing jazz for dinner";
    state.requests=[];showCuratedResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);state.requests.push(p);
      return {scope:"provider_curated",query:p.q,mode:p.mode,sources:[{id:"spotify--fixture"}],
        source:p.source?{id:p.source}:null,categories:[],selected:null,items:[],
        status:p.source?"empty_or_unconfirmed":"choose_source"};
    };
  `);
  await run('runSearch()');
  assert.equal(run('state.requests.length'),1);
  assert.equal(run('state.requests[0].source'),"");
  assert.equal(run('state.requests[0].profile'),"david");
  assert.equal(run('state.searchResults.status'),"choose_source");
  await run('runCuratedSearch(activeCuratedIntent(),"spotify--fixture")');
  assert.equal(run('state.requests.length'),2);
  assert.equal(run('state.requests[1].source'),"spotify--fixture");
  assert.equal(run('$("#searchInput").value'),"relaxing jazz for dinner");
});

test('curated response refuses foreign items and stale scope and preserves literal fallback',async()=>{
  const {run}=standalone();
  run(`state.view="search";$("#searchInput").value="mood: dinner";
    showCuratedResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){}toString(){return "fixture"}};
    api=async()=>({scope:"provider_curated",query:"dinner",mode:"context",
      sources:[{id:"spotify--fixture"}],source:{id:"spotify--fixture"},
      categories:[],selected:null,items:[{uri:"spotify--foreign://playlist/1"}],status:"returned"});
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"spotify--fixture")');
  assert.equal(run('state.searchResults.status'),"request_failed");
  assert.equal(run('state.searchResults.items.length'),0);
  run('state.literalSearchQuery=$("#searchInput").value');
  assert.equal(run('activeCuratedIntent()'),null);
  run('state.literalSearchQuery=null;state.searchEngine="legacy"');
  assert.equal(run('activeCuratedIntent()'),null);
  run(`state.searchEngine="2";state.searchProfile="all";
    api=()=>new Promise(resolve=>{state.finishCurated=resolve});
  `);
  const pending=run('runSearch()');
  run('state.searchProfile="david";state.finishCurated({scope:"provider_curated",query:"dinner",mode:"context",sources:[],source:null,categories:[],items:[],status:"choose_source"})');
  await pending;
  assert.notEqual(run('state.searchResults.status'),"choose_source");
});

test('context evidence labels title aliases, category evidence and unconfirmed facets safely',()=>{
  const {run}=standalone();
  const result=run(`contextEvidenceMarkup({context_evidence:{
    matched:[{kind:"mood",value:"relaxing",origin:"title",match:"alias",phrase:"chill"},
      {kind:"genre",value:"jazz",origin:"category",match:"exact",phrase:"jazz"}],
    missing:[{kind:"occasion",value:"<dinner>"}]}})`);
  assert.match(result,/relaxing \(title: chill\)/);
  assert.match(result,/jazz \(category name\)/);
  assert.match(result,/Unconfirmed: &lt;dinner&gt;/);
  assert.ok(!result.includes("<dinner>"));
});

test('combined discovery rejects unverified category provenance and duplicate identities',async()=>{
  const {run}=standalone();
  run(`state.view="search";$("#searchInput").value="relaxing jazz for dinner";
    showCuratedResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    state.requests=[];
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);state.requests.push(p);
      const source={id:p.source,kind:"categories"};
      const category={id:"jazz",name:"Jazz"};
      return {scope:"provider_curated",query:p.q,mode:p.mode,sources:[source],source,
        categories:[category],selected:null,combine_requested:true,
        combined:{sections:[{...category,status:"returned",count:1}],returned_count:1,unique_count:1},
        items:[{uri:p.source+"://playlist/1",curated_categories:[{id:"foreign",name:"Foreign"}]}],
        status:"returned"};
    };
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"spotify--fixture","",false,true)');
  assert.equal(run('state.requests[0].combine'),"1");
  assert.equal(run('state.searchResults.status'),"request_failed");
  assert.equal(run('state.searchResults.items.length'),0);
  run(`const previousApi=api;
    api=async path=>{
      const data=await previousApi(path);
      data.items[0].curated_categories=[{id:"jazz",name:"Jazz"}];
      return data;
    };
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"spotify--fixture","",false,true)');
  assert.equal(run('state.searchResults.status'),"returned");
  assert.equal(run('state.searchResults.items.length'),1);
  run(`const validApi=api;
    api=async path=>{
      const data=await validApi(path);
      data.items.push({...data.items[0]});
      data.combined.returned_count=2;
      return data;
    };
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"spotify--fixture","",false,true)');
  assert.equal(run('state.searchResults.status'),"request_failed");
});

test('wider catalog rejects foreign query provenance and station identities',async()=>{
  const {run}=standalone();
  run(`state.view="search";$("#searchInput").value="relaxing jazz for dinner";
    showCuratedResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    state.requests=[];
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);state.requests.push(p);
      const source={id:p.source,kind:"stations"};
      return {scope:"provider_curated",query:p.q,mode:p.mode,sources:[source],source,
        categories:[],selected:null,combined:null,catalog_requested:true,
        catalog:{sections:[{query:p.q,status:"returned",count:1}],returned_count:1,unique_count:1},
        items:[{uri:p.source+"://playlist/pl.one",catalog_queries:["unverified"]}],
        status:"returned"};
    };
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"apple_music--fixture","",false,false,true)');
  assert.equal(run('state.requests[0].catalog'),"1");
  assert.equal(run('state.searchResults.status'),"request_failed");
  run(`const originalCatalogApi=api;
    api=async path=>{
      const data=await originalCatalogApi(path);
      data.items[0].catalog_queries=[data.query];
      return data;
    };
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"apple_music--fixture","",false,false,true)');
  assert.equal(run('state.searchResults.status'),"returned");
  run(`const validCatalogApi=api;
    api=async path=>{
      const data=await validCatalogApi(path);
      data.items[0].uri="apple_music--fixture://playlist/ra.station";
      return data;
    };
  `);
  await run('runCuratedSearch(activeCuratedIntent(),"apple_music--fixture","",false,false,true)');
  assert.equal(run('state.searchResults.status'),"request_failed");
});

test('compound search routes only intended complete or explicit compound requests',()=>{
  const {run}=standalone();
  for(const query of ["Mellow acoustic rock from the 1970s, similar to the Eagles",
    "rock similar to Fleetwood Mac","relaxing jazz from 1970s",
    "classic rock from the 1970s for a dinner party",
    "jazz from the 1960s for a quiet evening",
    "albums by artists similar to the Eagles from the 1970s",
    "Show albums from bands like Fleetwood Mac",
    "Find calm jazz like Miles Davis from 1960s for dinner",
    "jazz albums from 1970s for dinner",
    "discover: jazz from 1970s similar to Miles Davis without vocals",
    "songs by artists similar to Eagles from 1970s",
    "find upbeat 80s pop for driving","90s alternative rock for a road trip",
    "music from the seventies for a dinner party"]){
    assert.equal(run("parsePlanIntent("+JSON.stringify(query)+")").query,query);
  }
  for(const query of ["artists similar to Eagles","Eagles albums from 1970s",
    "jazz albums from 1970s","relaxing jazz for dinner","Dreams"]){
    assert.equal(run("parsePlanIntent("+JSON.stringify(query)+")"),null,query);
  }
});

test('compound planner refuses foreign album provenance and mismatched years',async()=>{
  const {run}=standalone();
  run(`state.view="search";state.searchProfile="david";
    $("#searchInput").value="mellow rock from 1970s similar to Eagles";
    showPlanResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    state.requests=[];
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);state.requests.push(p);
      const source={id:"apple_music--fixture",supported:true};
      const artist={uri:source.id+"://artist/2",name:"Related"};
      return {query:p.q,profile:p.profile,provider:p.provider,
        plan:{facets:[],era:{from:1970,to:1979},artist:"Eagles"},
        sources:[source],source:p.source?source:null,seeds:[],
        selected:p.seed?{uri:p.seed}:null,artists:p.seed?[artist]:[],
        sections:p.seed?[{uri:artist.uri,status:"returned"}]:[],
        items:p.seed?[{uri:source.id+"://album/1",year:1976,related_artists:[artist]}]:[],
        status:p.seed?"returned":p.source?"choose_seed":"choose_source"};
    };
  `);
  await run('runSearch()');
  assert.equal(run('state.requests[0].source'),"");
  assert.equal(run('state.searchResults.status'),"choose_source");
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture",seed:"apple_music--fixture://artist/1"})');
  assert.equal(run('state.searchResults.status'),"returned");
  run(`const validPlanApi=api;
    api=async path=>{const data=await validPlanApi(path);data.items[0].year=1980;return data};
  `);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture",seed:"apple_music--fixture://artist/1"})');
  assert.equal(run('state.searchResults.status'),"request_failed");
  run(`api=async path=>{const data=await validPlanApi(path);data.items[0].related_artists=[{uri:"apple_music--foreign://artist/2"}];return data};`);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture",seed:"apple_music--fixture://artist/1"})');
  assert.equal(run('state.searchResults.status'),"request_failed");
  run('state.literalSearchQuery=$("#searchInput").value');
  assert.equal(run('activePlanIntent()'),null);
});


test('compound streaming catalog requires selected source and verified query provenance',async()=>{
  const {run}=standalone();
  run(`state.view="search";state.searchProfile="david";
    $("#searchInput").value="jazz from the 1960s for a quiet evening";
    showPlanResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    state.requests=[];
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);state.requests.push(p);
      const source={id:"apple_music--fixture",supported:true};
      const item={uri:source.id+"://album/1",year:1965,catalog_queries:["jazz 1960s"]};
      return {query:p.q,profile:p.profile,provider:p.provider,
        plan:{route:"library_genre_era",facets:[{kind:"genre",concept:"jazz"}],era:{from:1960,to:1969},artist:""},
        sources:[source],source:p.source?source:null,seeds:[],selected:null,artists:[],sections:[],
        items:p.source?[item]:[],genre:null,library_supported:false,
        catalog:p.source?{sections:[{query:"jazz albums 1960s",status:"empty_or_unconfirmed"},
          {query:"jazz 1960s",status:"returned"},
          {query:"jazz",status:"empty_or_unconfirmed"}],unique_count:1,returned_count:1}:null,
        status:p.source?"returned":"choose_source"};
    };
  `);
  await run('runSearch()');
  assert.equal(run('state.requests[0].source'),"");
  assert.equal(run('state.searchResults.status'),"choose_source");
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture"})');
  assert.equal(run('state.searchResults.status'),"returned");
  run(`const validCatalog=api;
    api=async path=>{const data=await validCatalog(path);data.items[0].catalog_queries=["foreign"];return data};`);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture"})');
  assert.equal(run('state.searchResults.status'),"request_failed");
  run(`api=async path=>{const data=await validCatalog(path);data.items[0].uri="apple_music--foreign://album/1";return data};`);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture"})');
  assert.equal(run('state.searchResults.status'),"request_failed");
  run(`api=async path=>{const data=await validCatalog(path);data.items[0].year=1970;return data};`);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture"})');
  assert.equal(run('state.searchResults.status'),"request_failed");
});



test('broader genre support is visibly distinct from full evidence',()=>{
  const {run}=standalone();
  const text=run(`planEvidenceMarkup({plan_evidence:{
    matched:[{value:"1970s",origin:"release_year",phrase:"1975"}],
    supporting:[{kind:"genre_family",value:"classic rock",origin:"genre_metadata",phrase:"Rock"}],
    missing:[{value:"classic rock"},{value:"dinner party"}]}})`);
  assert.match(text,/Broader provider genre label: Rock/);
  assert.match(text,/Unconfirmed: classic rock, dinner party/);
});



test('short ambiguous spelling is optional, not presented as a replacement',()=>{
  const {run}=standalone();
  const markup=run('searchCorrectionMarkup({suggested_query:"Bexx",correction_reason:"artist_alternative"})');
  assert.match(markup,/Also try: /);
  assert.doesNotMatch(markup,/Likely match/);
});


test('native genre source remains explicit and rejects foreign catalog items',async()=>{
  const {run}=standalone();
  run(`state.view="search";state.searchProfile="david";$("#searchInput").value="genre: jazz";
    showGenreResults=()=>{};state.requests=[];
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);state.requests.push(p);
      const choice={id:"apple_music--fixture",label:"Apple Music"};
      return {scope:p.source?"native_catalog":"shared_library",query:p.q,kind:p.kind,
        era_range:p.era,profile:p.profile,provider:p.provider,sources:[choice],
        source:p.source?choice:null,choices:[],selected:null,
        items:p.source?[{uri:choice.id+"://track/1",catalog_queries:["jazz songs"]}]:[],
        catalog:p.source?{sections:[{query:"jazz songs",status:"returned",count:1,scanned:1},
          {query:"jazz",status:"empty_or_unconfirmed",count:0,scanned:0}],unique_count:1,returned_count:1}:null,
        status:p.source?"returned":"choose_source"};
    };
  `);
  await run('runSearch()');
  assert.equal(run('state.requests[0].source'),"");
  assert.equal(run('state.searchResults.status'),"choose_source");
  await run('runGenreSearch(activeGenreIntent(),"","tracks",false,"apple_music--fixture")');
  assert.equal(run('state.searchResults.status'),"returned");
  run(`const validGenre=api;api=async path=>{const data=await validGenre(path);
    data.items[0].uri="apple_music--foreign://track/1";return data};`);
  await run('runGenreSearch(activeGenreIntent(),"","tracks",false,"apple_music--fixture")');
  assert.equal(run('state.searchResults.status'),"request_failed");
});


test('song and artist-based recommendations are displayed separately with safe provenance',()=>{
  const {run}=standalone();
  const markup=run(`renderDiscoveryMarkup({kind:"tracks",discovery:{data:{
    status:"returned",tracks:[{uri:"apple_music--fixture://track/1",name:"Direct song"}],
    related_anchor:{name:"A < B"},related_status:"returned",
    related_tracks:[{uri:"apple_music--fixture://track/2",name:"Broader song",
      recommendation_artist:{name:"Related < Artist"}}]}}})`);
  assert.match(markup,/data-direct-discovery/);
  assert.match(markup,/Similar songs \(1\)/);
  assert.match(markup,/data-related-discovery/);
  assert.match(markup,/Songs by related artists \(1\)/);
  assert.match(markup,/not verified song-level similarity/);
  assert.match(markup,/A &lt; B/);
  assert.match(markup,/Related &lt; Artist/);
});


test('genre evidence identifies narrower style as subgenre rather than exact label',()=>{
  const {run}=standalone();
  const markup=run(`planEvidenceMarkup({plan_evidence:{matched:[
    {kind:"genre",value:"soul",match:"subgenre",origin:"genre_metadata",phrase:"Neo Soul"}],
    missing:[],supporting:[]}})`);
  assert.match(markup,/subgenre of requested style/);
  assert.match(markup,/Neo Soul/);
});

test('conversational phrasing preserves title escapes and comparative mood',()=>{
  const {run}=standalone();
  assert.equal(run('parseGenreIntent("Play some classic rock from the seventies").era.from'),1970);
  assert.equal(run('parseGenreIntent("Find me some eighties pop").seed'),"pop");
  assert.equal(run('parseCuratedIntent("Find music to listen to while cooking").seed'),"music for cooking");
  assert.equal(run('parseRelationIntent("songs like Hotel California but more upbeat").seed'),"Hotel California");
  assert.equal(run('parseRelationIntent("songs like Hotel California but more upbeat").comparativeMood'),"upbeat");
  assert.equal(run('parsePlanIntent("Hotel California")'),null);
  assert.equal(run('parsePlanIntent("Summer of 69")'),null);
});


test('era playlist mode rejects foreign URI and preserves title-only period provenance',async()=>{
  const {run}=standalone();
  run(`state.view="search";state.searchProfile="david";
    $("#searchInput").value="find upbeat 80s pop for driving";
    showPlanResults=()=>{};
    globalThis.URLSearchParams=class {constructor(v){this.v=v}toString(){return JSON.stringify(this.v)}};
    api=async path=>{
      const p=JSON.parse(path.split("?")[1]);
      const source={id:"apple_music--fixture",supported:true};
      const queries=[p.q,"80s pop upbeat road trip","1980s pop"];
      return {query:p.q,profile:p.profile,provider:p.provider,playlist_mode:true,
        plan:{route:"library_genre_era",facets:[{kind:"genre",concept:"pop"},{kind:"mood",concept:"upbeat"},
          {kind:"occasion",concept:"road trip"}],era:{from:1980,to:1989},artist:""},
        sources:[source],source,seeds:[],artists:[],sections:[],selected:null,genre:null,
        items:[{uri:source.id+"://playlist/pl.one",catalog_queries:[queries[0]]}],
        catalog:{sections:queries.map(query=>({query,status:"returned"})),unique_count:1,returned_count:1},
        status:"returned"};
    };
  `);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture",playlists:true})');
  assert.equal(run('state.searchResults.status'),"returned");
  run(`const validEraPlaylist=api;
    api=async path=>{const data=await validEraPlaylist(path);
      data.items[0].uri="apple_music--foreign://playlist/pl.one";return data};
  `);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture",playlists:true})');
  assert.equal(run('state.searchResults.status'),"request_failed");
  run(`api=async path=>{const data=await validEraPlaylist(path);
    data.items[0].catalog_queries=["foreign"];return data};`);
  await run('runPlanSearch(activePlanIntent(),{source:"apple_music--fixture",playlists:true})');
  assert.equal(run('state.searchResults.status'),"request_failed");
});


test('provider description matches are identified separately from title evidence',()=>{
  const {run}=standalone();
  const markup=run(`contextEvidenceMarkup({context_evidence:{
    matched:[{value:"relaxing",origin:"description",match:"alias",phrase:"mellow"},
      {value:"1970–1979",origin:"description",match:"alias",phrase:"seventies"}],
    missing:[{value:"dinner party"}]}})`);
  assert.match(markup,/relaxing \(provider description: mellow\)/);
  assert.match(markup,/1970–1979 \(provider description: seventies\)/);
  assert.match(markup,/Unconfirmed: dinner party/);
});


test('named progressive snapshots use selected scope and stop rendering after a profile switch',async()=>{
  const {run}=standalone();
  run(`window.ReadableStream=function(){};window.TextDecoder=function(){};
    state.searchProfile="david";$("#searchInput").value="Eagles";
    state.rendered=[];showSearchResults=()=>state.rendered.push(state.searchResults);
    readCatalogStream=async(path,options,onSnapshot)=>{
      state.streamPath=path;
      onSnapshot({artists:[{name:"Eagles"}],search_meta:{stage:"stream",
        account_catalog_may_be_incomplete:true,source_states:{apple_music:"results_returned",spotify:"pending"}}});
      state.searchProfile="alexis";
      onSnapshot({artists:[{name:"Stale"}],search_meta:{stage:"stream"}});
      return {artists:[{name:"Stale"}],search_meta:{stage:"full"}};
    };
  `);
  await run('runSearch()');
  assert.match(run('state.streamPath'),/profile=david/);
  assert.equal(run('state.rendered.length'),1);
  assert.equal(run('state.rendered[0].artists[0].name'),"Eagles");
  assert.match(run('catalogProgressNotice(state.rendered[0].search_meta)'),/Selected account catalog coverage may be limited/);
});


test('search results show actual source services without expanding choices',()=>{
  const {run}=standalone();
  const apple=run(`searchItemMarkup({uri:"apple_music--account://track/1",name:"Midnight Memories"},true)`);
  assert.match(apple,/search-service-apple">Apple Music<\/span>/);
  assert.doesNotMatch(apple,/search-service-spotify/);
  const spotify=run(`searchItemMarkup({uri:"spotify--account://track/1",name:"Midnight Memories"})`);
  assert.match(spotify,/search-service-spotify">Spotify<\/span>/);
  assert.doesNotMatch(spotify,/search-service-apple/);
  const both=run(`searchItemMarkup({uri:"apple_music--account://track/1",name:"Midnight Memories",
    search_sources:[{uri:"apple_music--account://track/1"},{uri:"apple_music--account://track/2"},
      {uri:"spotify--account://track/3"}]})`);
  assert.equal((both.match(/search-service-apple"/g)||[]).length,1);
  assert.equal((both.match(/search-service-spotify"/g)||[]).length,1);
  assert.match(both,/3 matching sources/);
  const library=run(`searchItemMarkup({uri:"library://track/1",providers:["apple_music","spotify"]})`);
  assert.match(library,/search-service-library">Library<\/span>/);
  assert.doesNotMatch(library,/search-service-(apple|spotify)/);
  assert.doesNotMatch(run(`itemMarkup({uri:"spotify://track/1"})`),/search-services/);
});

test('downward keyboard dismissal preserves search state and ignores other gestures',()=>{
  const {run}=standalone();
  run(`state.view="search";state.searchResults={tracks:[{name:"Midnight Memories"}]};
    state.searchRequestId=17;state.searchFullKey="active";state.searchController=new AbortController();
    state.events={};state.blurs=0;
    const input={value:"midnight memories",blur(){state.blurs++;document.activeElement=null}};
    document.activeElement=input;
    const view={addEventListener(name,fn){state.events[name]=fn}};
    const button={addEventListener(){}};
    document.querySelector=s=>s==="#searchInput"?input:s==="#searchView"?view:button;
    syncSearchViewport=()=>{};
    const sendTouch=(name,x,y,count=1,excluded=false)=>{
      const touch={identifier:1,clientX:x,clientY:y};
      state.events[name]({touches:Array(count).fill(touch),changedTouches:[touch],
        target:{closest:s=>s.includes("#searchScroll")?true:excluded}});
    };
    wireSearchKeyboardDismiss();
    sendTouch("touchstart",10,10);sendTouch("touchmove",75,15);
    sendTouch("touchend",75,90,0);
    sendTouch("touchstart",10,100);sendTouch("touchend",10,20,0);
    sendTouch("touchstart",10,10,2);sendTouch("touchend",10,100,0);
    sendTouch("touchstart",10,10,1,true);sendTouch("touchend",10,100,0);
    sendTouch("touchstart",10,10);state.events.touchcancel();sendTouch("touchend",10,100,0);
  `);
  assert.equal(run('state.blurs'),0);
  run('sendTouch("touchstart",10,10);sendTouch("touchmove",15,70)');
  assert.equal(run('state.blurs'),1);
  assert.equal(run('input.value'),"midnight memories");
  assert.equal(run('state.searchResults.tracks[0].name'),"Midnight Memories");
  assert.equal(run('state.searchRequestId'),17);
  assert.equal(run('state.searchFullKey'),"active");
  assert.equal(run('state.searchController.signal.aborted'),false);
});


test('search category tabs show live counts and filter the existing result set',()=>{
  const {run}=standalone();
  run(`state.searchType="all";state.searchResults={
    tracks:[{uri:"apple_music://track/1"},{uri:"spotify://track/2"}],
    artists:[{uri:"apple_music://artist/1"}],
    albums:[{uri:"spotify://album/1"},{uri:"apple_music://album/2"},{uri:"spotify://album/3"}],
    playlists:[],radio:[{uri:"spotify://radio/1"}]
  };`);
  const markup=run('searchCategoryTabs(state.searchResults)');
  for(const [type,count] of [["songs",2],["artists",1],["albums",3],["playlists",0],["radio",1]]){
    assert.match(markup,new RegExp('data-search-tab="'+type+'"'));
    assert.match(markup,new RegExp(type==='songs'?'Songs <span class="search-tab-count">2':type==='artists'?'Artists <span class="search-tab-count">1':type==='albums'?'Albums <span class="search-tab-count">3':type==='playlists'?'Playlists <span class="search-tab-count">0':'Stations <span class="search-tab-count">1'));
  }
  assert.match(markup,/data-search-tab="all"[^>]*aria-pressed="true"/);
  run('state.searchType="songs"');
  assert.match(run('searchCategoryTabs(state.searchResults)'),/data-search-tab="songs"[^>]*aria-pressed="true"/);
  assert.equal(run('state.searchResults.tracks.length'),2);
  assert.equal(run('state.searchResults.albums.length'),3);
});
