// Actual WebKit layout against a simulated keyboard-reduced visual viewport.
// No real music service, production credentials, speaker or native keyboard.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const {webkit} = require("playwright");

const web = path.resolve(__dirname, "../standalone/web");
const types = {".html":"text/html",".js":"text/javascript",".css":"text/css",
  ".json":"application/json",".webmanifest":"application/manifest+json",".png":"image/png"};
const artist = {uri:"library://artist/1", name:"Eagles", media_type:"artist"};
const relatedArtist = {uri:"apple_music--fixture://artist/2",name:"America",media_type:"artist"};
const tracks = Array.from({length:8}, (_,i)=>({
  uri:"library://track/"+i, name:"Track "+(i+1), media_type:"track",
  artists:[artist], search_availability:"unknown"
}));
const album = {uri:"library://album/1",name:"Hotel California",media_type:"album",artists:[artist]};
const nativeSong = {uri:"spotify--fixture://track/1",name:"Dreams",media_type:"track",artists:[artist]};
const nativeRelated = {uri:"spotify--fixture://track/2",name:"Related song",media_type:"track",artists:[artist]};
const sourceExample = {uri:"apple_music--fixture://track/42",name:"Midnight Memories",
  media_type:"track",artists:[artist],search_sources:[
    {uri:"apple_music--fixture://track/42",name:"Midnight Memories"},
    {uri:"spotify--fixture://track/42",name:"Midnight Memories"},
  ]};

test("WebKit search results remain visible and scrollable above reduced viewport", async () => {
  let finishStream = null;
  let streamCount = 0;
  const fullAlbums = Array.from({length:40},(_,i)=>({...album,uri:"library://album/"+i,name:"Album "+(i+1)}));
  const server = http.createServer((req,res)=>{
    if (req.url.startsWith("/api/search-stream?")) {
      streamCount++;
      res.writeHead(200, {"Content-Type":"application/x-ndjson", "Cache-Control":"no-store"});
      const initial={artists:[artist],albums:[],tracks:[],playlists:[],radio:[],top_result:{kind:"artists",item:artist},search_meta:{stage:"stream",source_states:{library:"results_returned",apple_music:"pending",spotify:"pending"}}};
      res.write(JSON.stringify({event:"snapshot",data:initial})+"\n");
      finishStream=()=>res.end(JSON.stringify({event:"complete",data:{...initial,tracks:[...tracks,sourceExample],albums:fullAlbums,search_meta:{stage:"full",source_states:{library:"results_returned",apple_music:"results_returned",spotify:"results_returned"}}}})+"\n");
      return;
    }
    const file = path.resolve(web, "." + new URL(req.url,"http://localhost").pathname);
    const target = file === web ? path.join(web,"index.html") : file;
    if (!target.startsWith(web+path.sep) || !fs.existsSync(target) ||
        !fs.statSync(target).isFile()) {res.writeHead(404).end();return;}
    res.setHeader("Content-Type",types[path.extname(target)] || "application/octet-stream");
    fs.createReadStream(target).pipe(res);
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  let browser;
  try {
    browser=await webkit.launch();
    for (const [width,height,keyboardHeight] of [[390,844,400],[320,667,280]]) {
      const context=await browser.newContext({viewport:{width,height},isMobile:true,hasTouch:true,
        deviceScaleFactor:2,serviceWorkers:"block"});
      try {
        const page=await context.newPage();
        const playRequests=[];
        const catalogRequests=[];
        const discoveryRequests=[];
        const eraRequests=[];
        const genreRequests=[];
        const curatedRequests=[];
        const planRequests=[];
        let holdArtistDiscovery = false;
        let releaseArtistDiscovery = null;
        await page.addInitScript(()=>{
          const viewport=new EventTarget();
          Object.assign(viewport,{height:window.innerHeight,offsetTop:0,scale:1});
          Object.defineProperty(window,"visualViewport",{configurable:true,value:viewport});
          window.testViewport=viewport;
        });
        await page.route("**/api/**",async route=>{
          const url=new URL(route.request().url());
          if(["/api/search","/api/search-stream"].includes(url.pathname))catalogRequests.push(url.searchParams.get("q"));
          if(url.pathname==="/api/search-stream")return route.continue();
          let json={};
          if(url.pathname==="/api/info")json={frontend:"standalone",version:"test"};
          if(url.pathname==="/api/state")json={players:[{player_id:"fixture",name:"Test speaker",state:"idle",available:true}],queues:[]};
          if(url.pathname==="/api/play"){playRequests.push(route.request().postDataJSON());json={accepted:true};}
          if(url.pathname==="/api/search-plan"){
            const q=url.searchParams.get("q"),profile=url.searchParams.get("profile"),provider=url.searchParams.get("provider");
            const id=url.searchParams.get("source"),seed=url.searchParams.get("seed");
            const albumCatalog=q==="jazz from the 1960s for a quiet evening";
            const sources=[{id:"apple_music--fixture",label:"Apple Music · David",supported:true},
              {id:"spotify--fixture",label:"Spotify · David",supported:albumCatalog}];
            const source=sources.find(s=>s.id===id)||null;
            const anchor={uri:"apple_music--fixture://artist/seed",name:"Eagles",media_type:"artist"};
            const artist={uri:"apple_music--fixture://artist/related",name:"Related Artist",media_type:"artist"};
            const active=!!seed&&!!source?.supported;
            const playlistMode=url.searchParams.get("playlists")==="1";
            planRequests.push({q,profile,provider,id,seed,playlistMode});
            if(albumCatalog&&playlistMode){
              const queries=[q,"60s jazz quiet evening","1960s jazz"];
              json={query:q,profile,provider,sources,source,playlist_mode:true,library_supported:false,
                plan:{state:"structured",facets:[{kind:"genre",value:"jazz",concept:"jazz"},
                  {kind:"occasion",value:"a quiet evening",concept:"quiet evening"}],artist:"",
                  era:{from:1960,to:1969},route:"library_genre_era"},
                seeds:[],selected:null,artists:[],sections:[],genre:null,
                items:[{uri:id+"://playlist/catalog.era",name:"Quiet Jazz Classics",media_type:"playlist",
                  catalog_queries:[queries[0]],context_evidence:{matched:[
                    {kind:"genre",value:"jazz",origin:"title",match:"exact",phrase:"jazz"},
                    {kind:"occasion",value:"a quiet evening",origin:"description",match:"alias",phrase:"quiet evening"},
                    {kind:"era",value:"1960–1969",origin:"description",match:"alias",phrase:"sixties"}],
                    missing:[]}}],
                catalog:{sections:queries.map(query=>({query,status:"returned",count:1})),
                  unique_count:1,returned_count:1,description_count:1},
                status:"returned"};
            }else if(albumCatalog){
              json={query:q,profile,provider,sources,source,library_supported:profile==="all"&&provider==="all",
                plan:{state:"structured",facets:[{kind:"genre",value:"jazz",concept:"jazz"},
                  {kind:"occasion",value:"a quiet evening",concept:"quiet evening"}],artist:"",
                  era:{from:1960,to:1969},route:"library_genre_era"},
                seeds:[],selected:null,artists:[],sections:[],genre:null,
                items:source?[{uri:id+"://album/catalog",name:"Catalog Jazz Album",media_type:"album",
                  year:1965,catalog_queries:["jazz 1960s"],
                  plan_evidence:{matched:[{kind:"genre",value:"jazz",origin:"genre_metadata",phrase:"Jazz"},
                    {kind:"era",value:"1960–1969",origin:"release_year",phrase:"1965"}],
                    missing:[{kind:"occasion",value:"a quiet evening"}]}}]:[],
                catalog:source?{sections:[{query:id.startsWith("spotify--")?"jazz year:1960-1969":"jazz albums 1960s",
                  status:"empty_or_unconfirmed",scanned:0,count:0,unknown_year:0,outside_era:0,other_release:0},
                  {query:"jazz 1960s",status:"returned",scanned:2,count:1,
                  unknown_year:0,outside_era:1,other_release:0},{query:"jazz",status:"empty_or_unconfirmed",
                  scanned:0,count:0,unknown_year:0,outside_era:0,other_release:0}],
                  unique_count:1,returned_count:1,account_catalog_may_be_incomplete:true}:null,
                status:source?"returned":"choose_source"};
            }else json={query:q,profile,provider,sources,source,plan:{state:"structured",
              facets:[{kind:"genre",value:"acoustic rock",concept:"acoustic rock"},
                {kind:"mood",value:"mellow",concept:"relaxing"}],artist:"Eagles",
              era:{from:1970,to:1979},route:"related_albums"},
              seeds:source?.supported&&!seed?[anchor]:[],selected:active?anchor:null,
              artists:active?[artist]:[],sections:active?[{uri:artist.uri,name:artist.name,
                status:"returned",count:1,scanned:3,unknown_year:1,outside_era:1,other_release:0}]:[],
              items:active?[{uri:"apple_music--fixture://album/related",name:"Related Album",
                media_type:"album",year:1976,related_artists:[artist],
                plan_evidence:{matched:[{kind:"era",value:"1970–1979",origin:"release_year",phrase:"1976"},
                  {kind:"relation",value:"Eagles",origin:"native_relation",phrase:"Provider similar artist"}],
                  missing:[{kind:"genre",value:"acoustic rock"},{kind:"mood",value:"mellow"}]}}]:[],
              status:!source?"choose_source":!source.supported?"relation_unsupported":active?"returned":"choose_seed"};
          }
          if(url.pathname==="/api/search-curated"){
            const q=url.searchParams.get("q"),mode=url.searchParams.get("mode");
            const id=url.searchParams.get("source"),category=url.searchParams.get("category");
            const combine=url.searchParams.get("combine")==="1";
            const catalogRequested=url.searchParams.get("catalog")==="1";
            const profile=url.searchParams.get("profile"),provider=url.searchParams.get("provider");
            const sources=[
              {id:"spotify--fixture",label:"Spotify · David",kind:"categories"},
              {id:"apple_music--fixture",label:"Apple Music · David",kind:"stations"}
            ].filter(s=>(mode==="context"||mode===s.kind)&&
              (provider==="all"||s.id.startsWith(provider==="apple"?"apple_music--":"spotify--")));
            const source=sources.find(s=>s.id===id)||null;
            const facets=[{kind:"genre",value:"jazz",concept:"jazz"},
              {kind:"mood",value:"relaxing",concept:"relaxing"},
              {kind:"occasion",value:"dinner",concept:"dinner"}];
            const evidence=(matches)=>({
              matched:matches.map(([i,origin,match,phrase])=>({kind:facets[i].kind,
                value:facets[i].value,origin,match,phrase})),
              missing:facets.filter((f,i)=>!matches.some(m=>m[0]===i)).map(({kind,value})=>({kind,value}))
            });
            const categories=!catalogRequested&&source?.kind==="categories"?[
              {id:"jazz",name:"Dinner Jazz",matched_terms:["dinner","jazz"],
                context_evidence:evidence([[0,"title","exact","jazz"],[2,"title","exact","dinner"]])},
              {id:"chill",name:"Chill",matched_terms:[],context_evidence:evidence([[1,"title","alias","chill"]])},
              {id:"rock",name:"Rock",matched_terms:[],context_evidence:evidence([])}
            ]:[];
            const selected=categories.find(c=>c.id===category)||null;
            const combined=combine&&source?.kind==="categories"?{sections:[
              {id:"jazz",name:"Dinner Jazz",status:"returned",count:2},
              {id:"chill",name:"Chill",status:"request_failed",count:0}
            ],unique_count:2,returned_count:2}:null;
            const catalog=catalogRequested?{sections:[{query:q,status:"returned",count:1},
              {query:"dinner jazz",status:"empty_or_unconfirmed",count:0}],unique_count:1,returned_count:1,
              account_catalog_may_be_incomplete:true}:null;
            const items=catalog?[{uri:id+"://playlist/catalog.1",name:"Calm Jazz Dinner",media_type:"playlist",
              catalog_queries:[q],matched_terms:["jazz","dinner"],
              context_evidence:evidence([[0,"title","exact","jazz"],[1,"title","alias","calm"],[2,"title","exact","dinner"]])}]:(selected||combined)?[{uri:id+"://playlist/1",name:"Mellow Jazz Dinner",media_type:"playlist",matched_terms:["jazz","dinner"],
                context_evidence:evidence([[0,"title","exact","jazz"],[1,"title","alias","mellow"],[2,"title","exact","dinner"]])},
              {uri:id+"://playlist/2",name:"Other Music",media_type:"playlist",matched_terms:[],
                context_evidence:evidence([[0,"category","exact","jazz"],[2,"category","exact","dinner"]])}]:
              source?.kind==="stations"?[{uri:id+"://playlist/ra.1",name:"Personal station",media_type:"playlist",matched_terms:[],
                context_evidence:evidence([])}]:[];
            if(combined)items.forEach(item=>item.curated_categories=[{id:"jazz",name:"Dinner Jazz"}]);
            curatedRequests.push({q,mode,id,category,profile,provider,combine,catalogRequested});
            json={scope:"provider_curated",query:q,mode,sources,source,categories,selected,items,
              semantic:{state:"structured",facets},combined,combine_requested:combine,limited:!!combined,
              catalog,catalog_requested:catalogRequested,
              status:!source?"choose_source":catalog?"returned":combined?"limited":source.kind==="categories"&&!selected?"choose_category":"returned"};
          }
          if(url.pathname==="/api/search-genre"){
            const q=url.searchParams.get("q"), kind=url.searchParams.get("kind");
            const chosen=url.searchParams.get("genre"), era=url.searchParams.get("era");
            const genre={id:"12",name:"Classic Rock"};
            const profile=url.searchParams.get("profile"),provider=url.searchParams.get("provider");
            const sourceId=url.searchParams.get("source");
            const choice={id:"apple_music--fixture",label:"Apple Music · David"};
            const shared=profile==="all"&&provider==="all";
            genreRequests.push({q,kind,chosen,era,...(sourceId?{source:sourceId}:{})});
            const items=!chosen?[]:kind==="artists"?[artist]:kind==="tracks"?tracks:
              fullAlbums.slice(0,2).map(a=>({...a,year:1976,album_type:"album"}));
            if(sourceId){
              const term=q+" "+(kind==="tracks"?"songs":kind);
              json={scope:"native_catalog",query:q,kind,era_range:era,profile,provider,
                sources:[choice],source:choice,choices:[],selected:null,status:"returned",
                items:[{...nativeSong,uri:sourceId+"://"+kind.slice(0,-1)+"/123",name:"Native genre result",
                  catalog_queries:[term],plan_evidence:{matched:[{kind:"genre",value:q,
                    origin:"genre_metadata",phrase:q}],missing:[]}}],
                evidence_summary:{exact:1,broader:0,unconfirmed:0},
                catalog:{sections:[{query:term,status:"returned",scanned:1,count:1},
                  {query:q,status:"empty_or_unconfirmed",scanned:0,count:0}],
                  unique_count:1,returned_count:1}};
            }else json={scope:"shared_library",query:q,kind,era_range:era,profile,provider,
              sources:[choice],source:null,choices:shared?[genre]:[],
              selected:chosen?genre:null,items,status:chosen?"returned":shared?"choose_genre":"choose_source",
              ...(chosen&&era?{era_stats:{from:1970,to:1979,scanned:3,matched:2,
                outside_era:1,other_release:0,unknown_year:0}}:{})};
          }
          if(url.pathname==="/api/search-discovery"){
            discoveryRequests.push({uri:url.searchParams.get("uri"),catalog:url.searchParams.get("catalog")});
            if (url.searchParams.get("uri")===artist.uri && !url.searchParams.get("catalog")) {
              json={selected:artist,catalog:null,catalog_choices:[{uri:"apple_music--fixture://artist/1",label:"Apple Music · David"}],
                artists:[],status:"choose_source"};
            } else if (url.searchParams.get("uri")==="apple_music--fixture://artist/1" ||
                url.searchParams.get("uri")===artist.uri) {
              if (holdArtistDiscovery) {
                await new Promise(resolve=>{releaseArtistDiscovery=resolve;});
              }
              json={selected:artist,catalog:{uri:"apple_music--fixture://artist/1",label:"Apple Music · David"},
                catalog_choices:[{uri:"apple_music--fixture://artist/1",label:"Apple Music · David"}],
                artists:[relatedArtist],status:"returned"};
            } else if (url.searchParams.get("uri")===nativeSong.uri) {
              json={selected:nativeSong,catalog:{uri:nativeSong.uri,label:"Spotify"},
                catalog_choices:[{uri:nativeSong.uri,label:"Spotify"}],tracks:[nativeRelated],status:"returned"};
            } else json={selected:tracks[0],catalog:{uri:tracks[0].uri,label:"Apple Music · David"},
              catalog_choices:[{uri:tracks[0].uri,label:"Apple Music · David"}],
              tracks:[tracks[1]],status:"returned",related_anchor:{name:"Fixture Artist"},
              related_status:"returned",related_tracks:[{...tracks[2],
                recommendation_artist:{name:"Related Artist"}}]};
          }
          if(url.pathname==="/api/search-detail"){
            if (url.searchParams.get("uri")===nativeSong.uri) {
              json={selected:nativeSong,album,tracks:[nativeSong],notice:"",truncated:false};
            } else if (url.searchParams.get("uri")===relatedArtist.uri) {
              json={selected:relatedArtist,catalog:{uri:relatedArtist.uri,label:"Apple Music · David"},
                catalog_choices:[{uri:relatedArtist.uri,label:"Apple Music · David"}],tracks_label:"Top songs",
                albums:[],top_tracks:tracks,section_states:{albums:"empty_or_unconfirmed",top_tracks:"returned"}};
            } else if (url.searchParams.get("uri")===artist.uri) {
              const choices=[{uri:artist.uri,label:"Saved library"},{uri:"apple_music--fixture://artist/1",label:"Apple Music · David"}];
              const catalog=choices.find(c=>c.uri===url.searchParams.get("catalog"))||choices[1];
              const era=url.searchParams.get("era");
              if (era) {
                eraRequests.push({era,catalog:url.searchParams.get("catalog")});
                const [from,to]=era.split("-").map(Number);
                const chosen=url.searchParams.get("catalog");
                json={selected:artist,catalog:chosen?catalog:null,catalog_choices:choices,albums:[],
                  top_tracks:[],section_states:{},
                  era:{from,to,choose_source:!chosen}};
                if(chosen) {
                  json.albums=chosen===artist.uri?[]:fullAlbums.slice(0,2).map(a=>({...a,album_type:"album",year:1976}));
                  json.section_states={albums:"returned"};
                  json.era={from,to,matched:json.albums.length,scanned:4,unknown_year:1,
                    outside_era:chosen===artist.uri?2:0,other_release:1};
                }
              } else json={selected:artist,catalog,catalog_choices:choices,tracks_label:"Top songs",
                albums:fullAlbums.map(a=>({...a,album_type:"album",year:1976})),
                top_tracks:tracks,section_states:{albums:"returned",top_tracks:"returned"}};
            } else {
              const selected=tracks.find(t=>t.uri===url.searchParams.get("uri")) || fullAlbums.find(a=>a.uri===url.searchParams.get("uri"));
              json={selected,album:selected.media_type==="album"?selected:album,tracks,notice:"",truncated:false};
            }
          }
          if(url.pathname==="/api/search")json={
            artists:[artist],albums:[album],tracks:url.searchParams.get("q")==="Dreams"?[nativeSong]:tracks,playlists:[],radio:[],
            top_result:{kind:"artists",item:artist},
            search_meta:{stage:url.searchParams.get("stage")||"full",status:"results"}
          };
          await route.fulfill({json}).catch(error=>{
            if (url.pathname!=="/api/search-discovery") throw error;
          });
        });
        await page.goto("http://127.0.0.1:"+server.address().port+"/");
        await page.locator("#openSearch").click();
        assert.equal(await page.locator("#searchOptions").evaluate(el=>el.open),false);
        await page.locator("#searchOptions > summary").click();
        assert.equal(await page.locator("#searchOptions").evaluate(el=>el.open),true);
        await page.locator("#searchInput").fill("Eag");
        await page.evaluate(h=>{
          window.testViewport.height=h;
          window.testViewport.dispatchEvent(new Event("resize"));
        },keyboardHeight);
        await page.locator("#searchBody .recent-item").first().waitFor({state:"visible"});
        assert.equal(await page.locator("#searchOptions").evaluate(el=>el.open),false);
        const bounds=await page.locator("#searchView").boundingBox();
        const first=await page.locator("#searchBody .recent-item").first().boundingBox();
        const bar=await page.locator("#searchButton").boundingBox();
        assert.ok(bounds.y+bounds.height<=keyboardHeight+2,JSON.stringify(bounds));
        assert.ok(first.y+first.height<=keyboardHeight+2,JSON.stringify(first));
        assert.ok(bar.x+bar.width<=width+1,JSON.stringify(bar));
        const scroll=await page.locator("#searchScroll").evaluate(el=>{
          const overflow=el.scrollHeight>el.clientHeight;
          el.scrollTop=el.scrollHeight;
          return {overflow,top:el.scrollTop};
        });
        assert.ok(scroll.overflow && scroll.top>0,"results must scroll independently");
        await page.locator("#searchBody .catalog-progress strong").filter({hasText:"Updating results"}).waitFor();
        assert.equal(await page.locator("#searchInput").evaluate(el=>document.activeElement===el),true);
        const activeStreamCount=streamCount;
        await page.locator("#searchInput").press("Enter");
        await page.waitForFunction(()=>document.activeElement?.id!=="searchInput");
        assert.equal(streamCount,activeStreamCount,"Enter must not duplicate active automatic catalog");
        assert.ok(finishStream,"origin must have sent an incomplete snapshot");
        finishStream();finishStream=null;
        await page.locator("#searchBody .catalog-progress strong").filter({hasText:"Catalog results"}).waitFor();
        const categoryTabs=page.locator("#searchBody .search-category-tabs");
        await categoryTabs.locator('[data-search-tab="all"]').waitFor();
        assert.equal(await categoryTabs.locator('[data-search-tab="songs"]').textContent(),"Songs 9");
        assert.equal(await categoryTabs.locator('[data-search-tab="artists"]').textContent(),"Artists 1");
        assert.equal(await categoryTabs.locator('[data-search-tab="albums"]').textContent(),"Albums 40");
        const beforeCategorySwitch=catalogRequests.length;
        await categoryTabs.locator('[data-search-tab="songs"]').click();
        assert.equal(await page.locator('#searchBody [data-search-kind="tracks"]').count(),1);
        assert.equal(await page.locator('#searchBody [data-search-kind="artists"]').count(),0);
        assert.equal(await page.locator('#searchBody [data-search-kind="tracks"] .search-result').count(),1,
          "a consolidated recording remains one result despite multiple playable sources");
        assert.equal(catalogRequests.length,beforeCategorySwitch,"category tabs must not issue a new catalog request");
        await categoryTabs.locator('[data-search-tab="artists"]').click();
        assert.equal(await page.locator('#searchBody [data-search-kind="artists"] .playable').count(),1);
        await categoryTabs.locator('[data-search-tab="albums"]').click();
        assert.equal(await page.locator('#searchBody [data-search-kind="albums"] .playable').count(),40);
        await categoryTabs.locator('[data-search-tab="all"]').click();
        await page.locator('[data-search-all="tracks"]').click();
        const labeled=page.locator('#searchBody .playable').filter({hasText:"Midnight Memories"}).first();
        assert.equal(await labeled.locator(".search-service-apple").textContent(),"Apple Music");
        assert.equal(await labeled.locator(".search-service-spotify").textContent(),"Spotify");
        assert.equal(await labeled.locator(".search-services").isVisible(),true);
        await page.locator("#searchOptions > summary").click();
        await page.locator('[data-type="all"]').click();
        await page.locator("#searchInput").click();
        await page.evaluate(h=>{
          window.testViewport.height=h;
          window.testViewport.dispatchEvent(new Event("resize"));
        },keyboardHeight);
        assert.equal(await page.locator("#dismissSearchKeyboard").count(),0);
        const searchCount=catalogRequests.length;
        await page.evaluate(()=>{
          const target=document.querySelector("#searchBody .recent-item");
          const gesture=(name,y,touches)=>{
            const touch={identifier:1,clientX:100,clientY:y};
            const event=new Event(name,{bubbles:true});
            Object.defineProperty(event,"touches",{value:touches?[touch]:[]});
            Object.defineProperty(event,"changedTouches",{value:[touch]});
            target.dispatchEvent(event);
          };
          gesture("touchstart",70,true);gesture("touchmove",135,true);
          gesture("touchend",135,false);
        });
        assert.equal(await page.locator("#searchInput").evaluate(el=>document.activeElement===el),false);
        assert.equal(await page.locator("#searchInput").inputValue(),"Eag");
        assert.equal(catalogRequests.length,searchCount,"swipe must not dispatch another search");
        assert.equal(playRequests.length,0,"swipe must not play music");
        await page.evaluate(h=>{
          window.testViewport.height=h;
          window.testViewport.dispatchEvent(new Event("resize"));
        },height);
        assert.equal(await page.locator("#dismissSearchKeyboard").count(),0);
        await page.locator("#searchInput").click();
        await page.evaluate(h=>{
          window.testViewport.height=h;
          window.testViewport.dispatchEvent(new Event("resize"));
        },keyboardHeight);
        assert.equal(await page.locator("#searchInput").evaluate(el=>document.activeElement===el),true);
        await page.evaluate(()=>{
          const target=document.querySelector("#searchBody .recent-item");
          for(const [name,y,touches] of [["touchstart",70,true],["touchend",135,false]]){
            const touch={identifier:1,clientX:100,clientY:y};
            const event=new Event(name,{bubbles:true});
            Object.defineProperty(event,"touches",{value:touches?[touch]:[]});
            Object.defineProperty(event,"changedTouches",{value:[touch]});
            target.dispatchEvent(event);
          }
        });
        assert.equal(await page.locator("#searchInput").evaluate(el=>document.activeElement===el),false);
        assert.equal(catalogRequests.length,searchCount,"second swipe must not duplicate search");
        await page.evaluate(h=>{
          window.testViewport.height=h;
          window.testViewport.dispatchEvent(new Event("resize"));
        },height);
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().click();
        await page.locator("#searchDetail .artist-source.active").waitFor();
        assert.equal(await page.locator("#searchDetailTitle").textContent(),"Artist");
        assert.equal(await page.locator('#searchDetail [data-search-kind="albums"] .playable').count(),40);
        assert.equal(await page.locator('#searchDetail [data-search-kind="tracks"] .playable').count(),8);
        holdArtistDiscovery=true;
        await page.locator("#discoverSongs").click();
        await page.locator('section[aria-label="Similar artists"]').filter({hasText:"Finding similar artists"}).waitFor();
        await page.locator('#searchDetail [data-search-kind="albums"] .playable').first().click();
        await page.locator("#searchDetail .detail-track").first().waitFor();
        await page.locator("#closeSearchDetail").click();
        await page.locator("#discoverSongs").waitFor();
        holdArtistDiscovery=false;
        releaseArtistDiscovery?.();
        await page.locator("#discoverSongs").click();
        await page.locator('section[aria-label="Similar artists"] .playable').first().waitFor();
        assert.equal(playRequests.length,0,"related artist discovery must not play");
        await page.locator('section[aria-label="Similar artists"] .playable').first().click();
        await page.locator("#searchDetail .detail-heading h2").filter({hasText:"America"}).waitFor();
        await page.locator("#closeSearchDetail").click();
        await page.locator("#searchDetail .detail-heading h2").filter({hasText:"Eagles"}).waitFor();
        assert.equal(await page.locator('section[aria-label="Similar artists"] .playable').count(),1);
        assert.equal(playRequests.length,0,"related artist browsing must not play");
        await page.locator("#searchDetail .artist-source").filter({hasText:"Saved library"}).click();
        await page.locator("#searchDetail .artist-source.active").filter({hasText:"Saved library"}).waitFor();
        await page.locator('#searchDetail [data-search-kind="albums"] .playable').first().click();
        await page.locator("#searchDetail .detail-track").first().waitFor();
        assert.equal(playRequests.length,0,"artist and nested album browsing must not play");
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator("#searchDetailTitle").textContent(),"Artist");
        assert.equal(await page.locator("#searchDetail .artist-source.active").textContent(),"Saved library");
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator("#searchInput").inputValue(),"Eag");
        await page.locator('[data-search-all="albums"]').click();
        assert.equal(await page.locator('[data-search-kind="albums"] .playable').count(),40);
        await page.locator('[data-search-kind="albums"] .playable').first().click();
        await page.locator("#searchDetail .detail-track").first().waitFor();
        assert.equal(playRequests.length,0,"browsing an album must not play");
        assert.equal(await page.locator("#searchDetail .detail-track").count(),8);
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator("#searchInput").inputValue(),"Eag");
        assert.equal(await page.locator('[data-search-kind="albums"] .playable').count(),40);
        await page.locator("#searchOptions > summary").click();
        await page.locator('[data-type="songs"]').click();
        await page.locator("#searchOptions > summary").click();
        await page.locator('[data-search-kind="tracks"] .playable').first().click();
        await page.locator("#searchDetail .detail-selected-song").waitFor();
        await page.locator("#searchDetail .detail-track.selected").waitFor();
        assert.equal(playRequests.length,0,"browsing a song must not play");
        await page.locator("#discoverSongs").click();
        await page.locator('section[aria-label="Similar songs"] .playable').first().waitFor();
        assert.equal(playRequests.length,0,"discovery must not play");
        await page.locator('section[aria-label="Similar songs"] .playable').first().click();
        await page.locator(".detail-selected-song").filter({hasText:tracks[1].name}).waitFor();
        assert.equal(playRequests.length,0,"related song review must not play");
        await page.locator("#closeSearchDetail").click();
        await page.locator(".detail-selected-song").filter({hasText:tracks[0].name}).waitFor();
        assert.equal(await page.locator('[data-direct-discovery] .playable').count(),1);
        await page.locator('[data-related-discovery] .playable').first().click();
        await page.locator(".detail-selected-song").filter({hasText:tracks[2].name}).waitFor();
        assert.equal(playRequests.length,0,"related artist song review must not play");
        await page.locator("#closeSearchDetail").click();
        await page.locator(".detail-selected-song").filter({hasText:tracks[0].name}).waitFor();
        assert.equal(await page.locator('[data-related-discovery] .playable').count(),1);
        await page.locator("#searchDetail .detail-play").filter({hasText:"Play song"}).click();
        await page.waitForFunction(()=>document.querySelector("#nowView").classList.contains("active"));
        assert.deepEqual(playRequests,[{queue_id:"fixture",media:tracks[0].uri}]);
        await page.locator("#openSearch").click();
        await page.locator("#clearSearch").click();
        assert.equal(await page.locator("#searchInput").inputValue(),"");
        assert.equal(await page.locator("#clearSearch").isVisible(),false);
        assert.equal(await page.locator("#searchBody .playable").count(),0);
        assert.equal(await page.locator("#searchInput").evaluate(el=>document.activeElement===el),true);
        // Conversational search uses ordinary catalog search for the seed.
        // Single-response mode avoids a held stream fixture for this case.
        await page.locator("#searchOptions > summary").click();
        await page.locator(".search-advanced > summary").click();
        await page.locator("#singleResponseCatalog").check();
        await page.locator(".search-advanced > summary").click();
        await page.locator("#searchOptions > summary").click();
        catalogRequests.length=0;
        discoveryRequests.length=0;
        const playCount=playRequests.length;
        await page.locator("#searchInput").fill("Artists like Eagles");
        await page.locator("#searchBody .relation-intent").waitFor();
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().waitFor();
        await page.locator("#searchButton").click();
        await page.waitForFunction(()=>document.querySelector("#searchBody .relation-intent")!==null);
        assert.ok(catalogRequests.length>0 && catalogRequests.every(q=>q==="Eagles"));
        assert.equal(discoveryRequests.length,0,"no discovery before selecting a seed");
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().click();
        await page.locator('section[aria-label="Similar artists"]').filter({hasText:"Choose a linked music source"}).waitFor();
        assert.deepEqual(discoveryRequests[0],{uri:artist.uri,catalog:""});
        await page.locator("[data-discovery-source]").first().click();
        await page.locator('section[aria-label="Similar artists"] .playable').first().waitFor();
        assert.equal(discoveryRequests.at(-1).catalog,"apple_music--fixture://artist/1");
        assert.equal(playRequests.length,playCount,"conversational discovery is read-only");
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator("#searchInput").inputValue(),"Artists like Eagles");
        await page.locator("#literalSearch").click();
        await page.locator("#searchBody .relation-intent").waitFor({state:"detached"});
        await page.waitForFunction(()=>document.querySelector("#searchBody [data-search-kind]")!==null);
        assert.ok(catalogRequests.includes("Artists like Eagles"));
        await page.locator("#clearSearch").click();
        catalogRequests.length=0;
        discoveryRequests.length=0;
        await page.locator("#searchInput").fill("Songs similar to Dreams");
        await page.locator('#searchBody [data-search-kind="tracks"] .playable').first().waitFor();
        assert.equal(await page.locator('#searchBody [data-search-kind="artists"]').count(),0);
        assert.equal(discoveryRequests.length,0);
        await page.locator('#searchBody [data-search-kind="tracks"] .playable').first().click();
        await page.locator('section[aria-label="Similar songs"] .playable').first().waitFor();
        assert.deepEqual(discoveryRequests[0],{uri:nativeSong.uri,catalog:""});
        assert.ok(catalogRequests.every(q=>q==="Dreams"));
        assert.equal(playRequests.length,playCount);
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator("#searchInput").inputValue(),"Songs similar to Dreams");
        await page.locator("#clearSearch").click();
        catalogRequests.length=0;
        discoveryRequests.length=0;
        await page.locator("#searchInput").fill("songs like Dreams but more upbeat");
        await page.locator("#searchBody .relation-intent").filter({hasText:"comparative mood cannot be verified"}).waitFor();
        await page.locator('#searchBody [data-search-kind="tracks"] .playable').first().click();
        await page.locator('section[aria-label="Similar songs"]').filter({hasText:"not filtered for that constraint"}).waitFor();
        assert.ok(catalogRequests.every(q=>q==="Dreams"));
        assert.equal(playRequests.length,playCount);
        await page.locator("#closeSearchDetail").click();
        await page.locator("#clearSearch").click();
        catalogRequests.length=0;
        discoveryRequests.length=0;
        await page.locator("#searchInput").fill("Eagles albums from the 1970s");
        await page.locator("#searchBody .relation-intent").filter({hasText:"1970–1979"}).waitFor();
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().click();
        await page.locator(".era-summary").filter({hasText:"Choose a catalog"}).waitFor();
        assert.deepEqual(eraRequests[0],{era:"1970-1979",catalog:null});
        assert.equal(await page.locator('#searchDetail [data-search-kind="albums"]').count(),0);
        await page.locator("[data-artist-source]").filter({hasText:"Apple Music"}).click();
        await page.locator(".era-summary").filter({hasText:"2 matching albums"}).waitFor();
        assert.equal(await page.locator('#searchDetail [data-search-kind="albums"] .playable').count(),2);
        assert.equal(await page.locator('#searchDetail [data-search-kind="tracks"]').count(),0);
        assert.equal(await page.locator("#discoverSongs").count(),0);
        await page.locator('#searchDetail [data-search-kind="albums"] .playable').first().click();
        await page.locator("#searchDetail .detail-track").first().waitFor();
        await page.locator("#closeSearchDetail").click();
        await page.locator(".era-summary").filter({hasText:"2 matching albums"}).waitFor();
        await page.locator("[data-artist-source]").filter({hasText:"Saved library"}).click();
        await page.locator(".era-summary").filter({hasText:"0 matching albums"}).waitFor();
        assert.deepEqual(eraRequests.at(-1),{era:"1970-1979",catalog:artist.uri});
        assert.equal(await page.locator('#searchDetail [data-search-kind="albums"]').count(),0);
        assert.equal(discoveryRequests.length,0);
        assert.equal(playRequests.length,playCount);
        assert.ok(catalogRequests.length && catalogRequests.every(q=>q==="Eagles"));
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator("#searchInput").inputValue(),"Eagles albums from the 1970s");
        await page.locator("#clearSearch").click();
        catalogRequests.length=0;
        await page.locator("#searchInput").fill("classic rock from the 1970s");
        await page.locator(".genre-intent").filter({hasText:"1970–1979"}).waitFor();
        await page.locator("[data-genre-choice]").filter({hasText:"Classic Rock"}).waitFor();
        assert.deepEqual(genreRequests.at(-1),{q:"classic rock",kind:"albums",chosen:"",era:"1970-1979"});
        assert.equal(await page.locator('#searchBody [data-search-kind]').count(),0);
        await page.locator("[data-genre-choice]").first().click();
        await page.locator("#searchBody .detail-notice").filter({hasText:"2 matching albums"}).waitFor();
        assert.deepEqual(genreRequests.at(-1),{q:"classic rock",kind:"albums",chosen:"12",era:"1970-1979"});
        assert.equal(await page.locator('#searchBody [data-search-kind="albums"] .playable').count(),2);
        assert.equal(await page.locator("[data-genre-kind]").count(),0);
        await page.locator('#searchBody [data-search-kind="albums"] .playable').first().click();
        await page.locator("#searchDetail .detail-track").first().waitFor();
        await page.locator("#closeSearchDetail").click();
        assert.equal(await page.locator('#searchBody [data-search-kind="albums"] .playable').count(),2);
        assert.equal(await page.locator("#searchInput").inputValue(),"classic rock from the 1970s");
        assert.equal(catalogRequests.length,0,"genre must not fan out to catalog search");
        assert.equal(playRequests.length,playCount);
        await page.locator("#clearSearch").click();
        await page.locator("#searchInput").fill("genre: classic rock");
        await page.locator("[data-genre-choice]").first().click();
        await page.locator('#searchBody [data-search-kind="tracks"] .playable').first().waitFor();
        await page.locator('[data-genre-kind="artists"]').click();
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().waitFor();
        assert.equal(genreRequests.at(-1).kind,"artists");
        const genreCount=genreRequests.length;
        await page.locator("#searchOptions > summary").click();
        await page.locator('[data-search-profile="david"]').click();
        await page.locator("#searchBody .detail-notice").filter({hasText:"shared library"}).waitFor();
        assert.equal(genreRequests.length,genreCount+1);
        assert.equal(await page.locator("#searchBody .playable").count(),0);
        await page.locator("[data-genre-source]").filter({hasText:"Apple Music"}).click();
        await page.locator(".genre-metadata").filter({hasText:"1 exact genre labels"}).waitFor();
        assert.equal(genreRequests.at(-1).source,"apple_music--fixture");
        await page.locator('#searchBody [data-search-kind="tracks"] .playable').filter({hasText:"Native genre result"}).waitFor();
        assert.equal(playRequests.length,playCount);
        await page.locator("#literalSearch").click();
        await page.locator(".genre-intent").waitFor({state:"detached"});
        await page.waitForFunction(()=>document.querySelector("#searchBody [data-search-kind]")!==null);
        assert.ok(catalogRequests.includes("genre: classic rock"));
        assert.equal(playRequests.length,playCount);
        await page.locator("#clearSearch").click();
        catalogRequests.length=0;
        await page.locator("#searchInput").fill("relaxing jazz for dinner");
        await page.locator(".curated-intent").waitFor();
        await page.locator("[data-curated-source]").filter({hasText:"Spotify"}).waitFor();
        await page.locator(".context-facets").filter({hasText:"genre: jazz · mood: relaxing · occasion: dinner"}).waitFor();
        assert.equal(curatedRequests.at(-1).profile,"david");
        assert.equal(curatedRequests.at(-1).id,"");
        await page.locator("[data-curated-source]").filter({hasText:"Spotify"}).click();
        await page.locator(".combined-discovery").filter({hasText:"2 unique results"}).waitFor();
        assert.match(await page.locator(".combined-discovery").textContent(),/Chill: 0 \(failed\)/);
        assert.equal(curatedRequests.at(-1).id,"spotify--fixture");
        assert.equal(curatedRequests.at(-1).category,"");
        assert.equal(curatedRequests.at(-1).combine,true);
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').first().waitFor();
        assert.equal(await page.locator("#playCurated").count(),0);
        await page.locator("#searchBody .search-edition").filter({hasText:"Found in: Dinner Jazz"}).first().waitFor();
        await page.locator("#widerCatalog").click();
        await page.locator(".catalog-discovery").filter({hasText:"1 unique playlists"}).waitFor();
        assert.equal(curatedRequests.at(-1).catalogRequested,true);
        assert.equal(curatedRequests.at(-1).id,"spotify--fixture");
        assert.equal(curatedRequests.at(-1).combine,false);
        await page.locator("#searchBody .search-edition").filter({hasText:"Catalog query: relaxing jazz for dinner"}).waitFor();
        assert.equal(await page.locator("#playCurated").count(),0);
        const beforeBack=curatedRequests.length;
        await page.locator("#backCurated").click();
        await page.locator(".combined-discovery").waitFor();
        assert.equal(curatedRequests.length,beforeBack);
        await page.locator("#searchBody .combined-category-options > summary").click();
        await page.locator("[data-curated-category]").filter({hasText:"Dinner Jazz"}).click();
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').first().waitFor();
        assert.equal(curatedRequests.at(-1).category,"jazz");
        assert.equal(curatedRequests.at(-1).combine,false);
        assert.equal(await page.locator(".combined-discovery").count(),0);
        assert.equal(await page.locator("#playCurated").count(),0);
        await page.locator('#searchBody section[data-search-kind="playlists"]').filter({hasText:"Name evidence for every facet"}).waitFor();
        await page.locator('#searchBody section[data-search-kind="playlists"]').filter({hasText:"Partial facet evidence"}).waitFor();
        await page.locator("#searchBody .context-evidence").filter({hasText:"Unconfirmed: relaxing"}).first().waitFor();
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').first().click();
        await page.locator(".curated-review").filter({hasText:"Mellow Jazz Dinner"}).waitFor();
        await page.locator(".curated-review .context-evidence").filter({hasText:"relaxing (title: mellow)"}).waitFor();
        assert.equal(await page.locator("#playCurated").textContent(),"Play playlist");
        assert.equal(playRequests.length,playCount);
        await page.locator("[data-curated-source]").filter({hasText:"Apple Music"}).click();
        await page.locator("#searchBody .detail-notice").filter({hasText:"not a general mood catalog"}).waitFor();
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').first().waitFor();
        assert.equal(curatedRequests.at(-1).id,"apple_music--fixture");
        assert.equal(curatedRequests.at(-1).combine,false);
        assert.equal(await page.locator("#playCurated").count(),0);
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').first().click();
        await page.locator("#playCurated").waitFor();
        assert.equal(await page.locator("#playCurated").textContent(),"Play station");
        assert.equal(playRequests.length,playCount);
        await page.locator("#widerCatalog").click();
        await page.locator(".catalog-discovery").waitFor();
        assert.equal(curatedRequests.at(-1).id,"apple_music--fixture");
        assert.equal(curatedRequests.at(-1).catalogRequested,true);
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').first().click();
        await page.locator("#playCurated").waitFor();
        assert.equal(await page.locator("#playCurated").textContent(),"Play playlist");
        assert.equal(playRequests.length,playCount);
        await page.locator("#backCurated").click();
        await page.locator("#searchBody .detail-notice").filter({hasText:"not a general mood catalog"}).waitFor();
        assert.equal(catalogRequests.length,0);
        await page.locator("#literalSearch").click();
        await page.locator(".curated-intent").waitFor({state:"detached"});
        await page.waitForFunction(()=>document.querySelector("#searchBody [data-search-kind]")!==null);
        assert.ok(catalogRequests.includes("relaxing jazz for dinner"));
        assert.equal(playRequests.length,playCount);
        await page.locator("#clearSearch").click();
        await page.locator("#searchInput").fill("mellow acoustic rock from the 1970s similar to Eagles");
        await page.locator(".plan-facets").filter({hasText:"release era: 1970–1979"}).waitFor();
        assert.equal(planRequests.at(-1).profile,"david");
        assert.equal(planRequests.at(-1).id,"");
        await page.locator("[data-plan-source]").filter({hasText:"Spotify"}).click();
        await page.locator(".detail-notice").filter({hasText:"No account was substituted"}).waitFor();
        assert.equal(planRequests.at(-1).id,"spotify--fixture");
        await page.locator("[data-plan-source]").filter({hasText:"Apple Music"}).click();
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().waitFor();
        assert.equal(planRequests.at(-1).seed,"");
        await page.locator('#searchBody [data-search-kind="artists"] .playable').first().click();
        await page.locator(".plan-sections").filter({hasText:"1 of 3 scanned"}).waitFor();
        assert.equal(planRequests.at(-1).seed,"apple_music--fixture://artist/seed");
        await page.locator(".plan-evidence").filter({hasText:"Unconfirmed: acoustic rock, mellow"}).waitFor();
        await page.locator('#searchBody [data-search-kind="albums"] .playable').first().waitFor();
        assert.equal(playRequests.length,playCount);
        await page.locator("#literalSearch").click();
        await page.locator(".plan-intent").waitFor({state:"detached"});
        await page.waitForFunction(()=>document.querySelector("#searchBody [data-search-kind]")!==null);
        assert.ok(catalogRequests.includes("mellow acoustic rock from the 1970s similar to Eagles"));
        assert.equal(playRequests.length,playCount);
        await page.locator("#clearSearch").click();
        await page.locator("#searchInput").fill("jazz from the 1960s for a quiet evening");
        await page.locator(".plan-facets").filter({hasText:"release era: 1960–1969"}).waitFor();
        assert.equal(planRequests.at(-1).id,"");
        await page.locator("[data-plan-source]").filter({hasText:"Apple Music"}).click();
        await page.locator(".plan-catalog").filter({hasText:"1 of 2 scanned"}).waitFor();
        assert.equal(planRequests.at(-1).id,"apple_music--fixture");
        assert.equal(planRequests.at(-1).seed,"");
        await page.locator(".plan-evidence").filter({hasText:"Unconfirmed: a quiet evening"}).waitFor();
        await page.locator('#searchBody [data-search-kind="albums"] .playable').filter({hasText:"Catalog Jazz Album"}).waitFor();
        await page.locator("[data-plan-playlist]").filter({hasText:"Apple Music"}).click();
        await page.locator(".plan-catalog").filter({hasText:"Contextual playlist catalog"}).waitFor();
        assert.equal(planRequests.at(-1).playlistMode,true);
        assert.equal(planRequests.at(-1).id,"apple_music--fixture");
        await page.locator("#searchBody .context-evidence").filter({hasText:"provider description: sixties"}).waitFor();
        await page.locator('#searchBody [data-search-kind="playlists"] .playable').filter({hasText:"Quiet Jazz Classics"}).click();
        await page.locator(".curated-review").filter({hasText:"Quiet Jazz Classics"}).waitFor();
        assert.equal(await page.locator("#playPlanPlaylist").count(),1);
        assert.equal(playRequests.length,playCount);
        await page.locator("[data-plan-source]").filter({hasText:"Apple Music"}).click();
        await page.locator('#searchBody [data-search-kind="albums"] .playable').filter({hasText:"Catalog Jazz Album"}).waitFor();
        assert.equal(planRequests.at(-1).playlistMode,false);
        assert.equal(playRequests.length,playCount);
        // Restore Everyone before continuing the existing short-input scope tests.
        await page.locator("#searchOptions > summary").click();
        await page.locator('[data-search-profile="all"]').click();
        await page.locator("#clearSearch").click();
        await page.locator("#searchInput").fill("Ea");

        await page.locator("#searchOptions > summary").click();
        await page.locator('[data-search-profile="david"]').click();
        await page.locator('[data-provider="spotify"]').click();
        await page.locator('[data-type="songs"]').click();
        assert.equal(await page.locator("#searchScope").textContent(),"David · Spotify · Songs");
        await page.locator(".search-advanced > summary").click();
        assert.equal(await page.locator("#classicSearch").isVisible(),true);
        assert.equal(await page.locator("#personalizeSearch").isVisible(),true);
        await page.locator("#searchView .search-back").click();
        assert.equal(await page.locator("html").evaluate(el=>el.classList.contains("search-view-active")),false);
      } finally {if(finishStream){finishStream();finishStream=null;}await context.close();}
    }
  } finally {
    if(browser)await browser.close();
    await new Promise(resolve=>server.close(resolve));
  }
});
