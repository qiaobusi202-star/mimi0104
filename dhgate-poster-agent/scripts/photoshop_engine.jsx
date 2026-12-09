/* Photoshop ExtendScript adapter. Config is embedded by poster_agent.py. */
(function () {
    var cfg = POSTER_AGENT_LAYOUT;
    var oldDialogs = app.displayDialogs, oldRuler = app.preferences.rulerUnits, oldType = app.preferences.typeUnits;
    var oldActive = app.documents.length ? app.activeDocument : null;
    var owned = [], ownsOutput = false, doc = null, root = new Folder(cfg.output_dir), report = {status:'running', photoshop_version:app.version, boards:[], edit_test:null};
    function json(v) {
        if (v === null || v === undefined) return 'null';
        if (typeof v === 'string') return '"' + v.replace(/\\/g,'\\\\').replace(/"/g,'\\"').replace(/\r/g,'\\r').replace(/\n/g,'\\n').replace(/\t/g,'\\t') + '"';
        if (typeof v === 'number' || typeof v === 'boolean') return String(v);
        var a=[], k;
        if (v instanceof Array) {for(k=0;k<v.length;k++)a.push(json(v[k]));return '['+a.join(',')+']';}
        for(k in v)if(v.hasOwnProperty(k))a.push(json(k)+':'+json(v[k]));return '{'+a.join(',')+'}';
    }
    function log() {if(!ownsOutput||!root.exists)return;var f=new File(root.fsName+'/build-report.json');f.encoding='UTF8';if(f.open('w')){f.write(json(report));f.close();}}
    function remember(d){owned.push(d);return d;}
    function closeOwned(d){var found=false;for(var i=owned.length-1;i>=0;i--)if(owned[i]===d){owned.splice(i,1);found=true;}if(found)try{d.close(SaveOptions.DONOTSAVECHANGES);}catch(e){}}
    function openOwned(path){
        var file=new File(path),existing=false,wanted=file.fsName;
        if($.os.toLowerCase().indexOf('windows')>=0)wanted=wanted.toLowerCase();
        for(var i=0;i<app.documents.length;i++)try{var current=app.documents[i].fullName.fsName;if($.os.toLowerCase().indexOf('windows')>=0)current=current.toLowerCase();if(current===wanted)existing=true;}catch(unsaved){}
        if(existing){
            // Open a saved on-disk snapshot, never borrow/close a user's live document.
            var folder=new Folder(root.fsName+'/Input-Snapshots');folder.create();var count=0,snapshot;
            do{snapshot=new File(folder.fsName+'/'+(++count)+'-'+file.name);}while(snapshot.exists);
            if(!file.copy(snapshot.fsName))throw Error('Cannot snapshot already-open reference '+path);
            if(!report.input_snapshots)report.input_snapshots=[];report.input_snapshots.push({original:path,snapshot:snapshot.fsName,uses:'saved_disk_bytes_not_unsaved_live_document'});file=snapshot;
        }
        return remember(app.open(file));
    }
    function activate(d){app.activeDocument=d;doc=d;}
    function color(h){var c=new SolidColor();c.rgb.hexValue=h;return c;}
    function bounds(l){var b=l.bounds;return [b[0].as('px'),b[1].as('px'),b[2].as('px'),b[3].as('px')];}
    function move(l,x,y){var b=bounds(l);l.translate(x-b[0],y-b[1]);}
    function fontExists(name){for(var i=0;i<app.fonts.length;i++)if(app.fonts[i].postScriptName===name)return true;return false;}
    function requireFont(name){if(!fontExists(name))throw Error('Missing exact PostScript font: '+name);}
    function shape(name,hex,points){
        var sp=new SubPathInfo();sp.closed=true;sp.operation=ShapeOperation.SHAPEADD;var arr=[];
        for(var i=0;i<points.length;i++){var p=new PathPointInfo();p.kind=PointKind.CORNERPOINT;p.anchor=points[i];p.leftDirection=points[i];p.rightDirection=points[i];arr.push(p);}sp.entireSubPath=arr;
        var path=doc.pathItems.add(name,[sp]);report.current_step='select path '+name;path.select();
        var a=new ActionDescriptor(),r=new ActionReference();r.putClass(stringIDToTypeID('contentLayer'));a.putReference(charIDToTypeID('null'),r);
        var u=new ActionDescriptor(),f=new ActionDescriptor(),rgb=new ActionDescriptor(),z=color(hex);
        rgb.putDouble(charIDToTypeID('Rd  '),z.rgb.red);rgb.putDouble(charIDToTypeID('Grn '),z.rgb.green);rgb.putDouble(charIDToTypeID('Bl  '),z.rgb.blue);
        f.putObject(charIDToTypeID('Clr '),charIDToTypeID('RGBC'),rgb);u.putObject(charIDToTypeID('Type'),stringIDToTypeID('solidColorLayer'),f);
        a.putObject(charIDToTypeID('Usng'),stringIDToTypeID('contentLayer'),u);report.current_step='create shape '+name;executeAction(charIDToTypeID('Mk  '),a,DialogModes.NO);
        var layer=doc.activeLayer;layer.name=name;report.current_step='remove temporary path '+name;path.remove();return layer;
    }
    function rectangle(name,x,y,w,h,hex){return shape(name,hex,[[x,y],[x+w,y],[x+w,y+h],[x,y+h]]);}
    function text(l,parent){
        requireFont(l.font);var layer=(parent||doc).artLayers.add();doc.activeLayer=layer;layer.kind=LayerKind.TEXT;layer.name=l.id;
        var t=layer.textItem;t.contents=l.text.replace(/\r\n|\n/g,'\r');t.font=l.font;t.size=l.size;t.position=[0,l.size*2];t.color=color(l.color);
        t.horizontalScale=100;t.verticalScale=100;t.tracking=l.tracking||0;t.antiAliasMethod=AntiAlias.SMOOTH;t.fauxBold=false;t.fauxItalic=false;t.ligatures=false;
        move(layer,l.x,l.y);if(t.font!==l.font)throw Error('Font substitution: '+l.id);return layer;
    }
    function image(l){
        var d=new ActionDescriptor();d.putPath(charIDToTypeID('null'),new File(l.path));executeAction(charIDToTypeID('Plc '),d,DialogModes.NO);
        var layer=doc.activeLayer;layer.name=l.id;var b=bounds(layer),w=b[2]-b[0],h=b[3]-b[1];
        if(w<=0||h<=0)throw Error('Empty image '+l.id);var scale=Math.min(l.width/w,l.height/h)*100;
        layer.resize(scale,scale,AnchorPosition.TOPLEFT);b=bounds(layer);move(layer,l.x+(l.width-(b[2]-b[0]))/2,l.y+(l.height-(b[3]-b[1]))/2);return layer;
    }
    function findUnique(parent,n){var found=[];for(var i=0;i<parent.layers.length;i++)if(parent.layers[i].name===n)found.push(parent.layers[i]);if(found.length!==1)throw Error('Layer path missing/ambiguous: '+n);return found[0];}
    function clone(l){
        var target=doc,ref=openOwned(l.source),item=ref;
        for(var i=0;i<l.layer_path.length;i++)item=findUnique(item,l.layer_path[i]);
        var clonedTexts=[];if(item.typename==='LayerSet')texts(item,clonedTexts);else if(item.kind===LayerKind.TEXT)clonedTexts.push({font:item.textItem.font});
        for(var ci=0;ci<clonedTexts.length;ci++){requireFont(clonedTexts[ci].font);allFonts[clonedTexts[ci].font]=true;}
        var cp=item.duplicate(target,ElementPlacement.PLACEATBEGINNING);closeOwned(ref);activate(target);cp.name=l.id;move(cp,l.x,l.y);return cp;
    }
    function savePSD(d,path){activate(d);var f=new File(path);if(f.exists)throw Error('Refuse overwrite '+path);var o=new PhotoshopSaveOptions();o.layers=true;o.embedColorProfile=true;o.maximizeCompatibility=true;d.saveAs(f,o,true);}
    function savePNG(d,path){activate(d);var f=new File(path);if(f.exists)throw Error('Refuse overwrite '+path);d.saveAs(f,new PNGSaveOptions(),true);}
    function texts(parent,result){for(var i=0;i<parent.layers.length;i++){var l=parent.layers[i];if(l.typename==='LayerSet')texts(l,result);else if(l.kind===LayerKind.TEXT)result.push({name:l.name,text:l.textItem.contents,font:l.textItem.font,bounds:bounds(l)});}return result;}
    function makeArtboard(b){
        var marker=doc.artLayers.add();marker.name='__board_anchor';
        if(doc.layerSets.length)marker.move(doc.layerSets[doc.layerSets.length-1],ElementPlacement.PLACEAFTER);
        doc.activeLayer=marker;
        var d=new ActionDescriptor(),r=new ActionReference();r.putClass(stringIDToTypeID('artboardSection'));d.putReference(charIDToTypeID('null'),r);
        var u=new ActionDescriptor(),rect=new ActionDescriptor(),abdata=new ActionDescriptor();
        rect.putDouble(stringIDToTypeID('top'),b.origin[1]);rect.putDouble(stringIDToTypeID('left'),b.origin[0]);rect.putDouble(stringIDToTypeID('bottom'),b.origin[1]+b.height);rect.putDouble(stringIDToTypeID('right'),b.origin[0]+b.width);
        abdata.putObject(stringIDToTypeID('artboardRect'),stringIDToTypeID('classFloatRect'),rect);u.putObject(stringIDToTypeID('artboard'),stringIDToTypeID('artboard'),abdata);u.putString(charIDToTypeID('Nm  '),b.id);
        d.putObject(charIDToTypeID('Usng'),stringIDToTypeID('artboardSection'),u);executeAction(charIDToTypeID('Mk  '),d,DialogModes.NO);doc.activeLayer.name=b.id;
        var layer=doc.activeLayer,edit=new ActionDescriptor(),ref=new ActionReference();ref.putIdentifier(charIDToTypeID('Lyr '),layer.id);edit.putReference(charIDToTypeID('null'),ref);edit.putObject(stringIDToTypeID('artboard'),stringIDToTypeID('artboard'),abdata);executeAction(stringIDToTypeID('editArtboardEvent'),edit,DialogModes.NO);
        return layer;
    }
    function artboardRect(l){var r=new ActionReference();r.putIdentifier(charIDToTypeID('Lyr '),l.id);var a=executeActionGet(r);return a.getObjectValue(stringIDToTypeID('artboard')).getObjectValue(stringIDToTypeID('artboardRect'));}
    function contentGroup(d){
        activate(d);var layers=[];for(var i=0;i<d.layers.length;i++)layers.push(d.layers[i]);
        var g=d.layerSets.add();g.name='Design Content';var anchor=g.artLayers.add();anchor.name='__temporary';
        for(var j=layers.length-1;j>=0;j--)layers[j].move(g.layers[0],ElementPlacement.PLACEBEFORE);anchor.remove();return g;
    }
    try {
        if(root.exists)throw Error('Output directory already exists; use a new version directory');
        if(!root.create())throw Error('Cannot create output directory');ownsOutput=true;
        app.displayDialogs=DialogModes.NO;app.preferences.rulerUnits=Units.PIXELS;app.preferences.typeUnits=TypeUnits.PIXELS;
        var psdDir=new Folder(root.fsName+'/PSD'),pngDir=new Folder(root.fsName+'/PNG');psdDir.create();pngDir.create();
        var i,j,b,l,d,opened,allFonts={};
        for(i=0;i<cfg.artboards.length;i++)for(j=0;j<cfg.artboards[i].layers.length;j++){l=cfg.artboards[i].layers[j];if(l.type==='text')allFonts[l.font]=true;}
        for(var fn in allFonts)if(allFonts.hasOwnProperty(fn))requireFont(fn);
        if(cfg.edit_test){requireFont(cfg.edit_test.latin_font);requireFont(cfg.edit_test.cjk_font);}
        for(i=0;i<cfg.artboards.length;i++){
            b=cfg.artboards[i];d=remember(app.documents.add(b.width,b.height,72,b.id,NewDocumentMode.RGB,DocumentFill.TRANSPARENT));activate(d);
            rectangle('__canvas_background',0,0,b.width,b.height,b.background);
            for(j=0;j<b.layers.length;j++){l=b.layers[j];if(l.type==='text')text(l);else if(l.type==='rect')rectangle(l.id,l.x,l.y,l.width,l.height,l.color);else if(l.type==='polygon')shape(l.id,l.color,l.points);else if(l.type==='image')image(l);else if(l.type==='clone')clone(l);}
            savePSD(d,psdDir.fsName+'/'+b.id+'.psd');closeOwned(d);opened=openOwned(psdDir.fsName+'/'+b.id+'.psd');activate(opened);
            if(opened.width.as('px')!==b.width||opened.height.as('px')!==b.height)throw Error('Reopened size mismatch '+b.id);
            report.boards.push({id:b.id,width:b.width,height:b.height,reopened:true,texts:texts(opened,[])});savePNG(opened,pngDir.fsName+'/'+b.id+'.png');closeOwned(opened);log();
        }
        var maxW=1,maxH=1;for(i=0;i<cfg.artboards.length;i++){b=cfg.artboards[i];maxW=Math.max(maxW,b.origin[0]+b.width);maxH=Math.max(maxH,b.origin[1]+b.height);}
        var master=remember(app.documents.add(maxW,maxH,72,cfg.name,NewDocumentMode.RGB,DocumentFill.TRANSPARENT));activate(master);var masterBlank=master.activeLayer;
        for(i=0;i<cfg.artboards.length;i++){
            b=cfg.artboards[i];activate(master);var ab=makeArtboard(b);var src=openOwned(psdDir.fsName+'/'+b.id+'.psd'),g=contentGroup(src);var cp=g.duplicate(master,ElementPlacement.PLACEATBEGINNING);closeOwned(src);activate(master);
            var holder=ab.artLayers.add();cp.move(holder,ElementPlacement.PLACEBEFORE);holder.remove();var anchor=findUnique(cp,'__canvas_background'),bb=bounds(anchor);cp.translate(b.origin[0]-bb[0],b.origin[1]-bb[1]);
            for(var cleanup=ab.layers.length-1;cleanup>=0;cleanup--)if(ab.layers[cleanup].name==='__board_anchor')ab.layers[cleanup].remove();
        }
        activate(master);masterBlank.remove();for(var extra=master.artLayers.length-1;extra>=0;extra--)if(master.artLayers[extra].name==='__board_anchor')master.artLayers[extra].remove();var masterPath=root.fsName+'/'+cfg.master_name;savePSD(master,masterPath);closeOwned(master);master=openOwned(masterPath);activate(master);
        report.master={path:masterPath,reopened:true,artboards:[]};
        for(i=0;i<cfg.artboards.length;i++){
            b=cfg.artboards[i];var board=findUnique(master,b.id),r=artboardRect(board);
            var rw=r.getDouble(stringIDToTypeID('right'))-r.getDouble(stringIDToTypeID('left')),rh=r.getDouble(stringIDToTypeID('bottom'))-r.getDouble(stringIDToTypeID('top'));
            if(rw!==b.width||rh!==b.height)throw Error('Native artboard dimensions mismatch '+b.id+' '+rw+'x'+rh);
            report.master.artboards.push({id:b.id,width:rw,height:rh,text_count:texts(board,[]).length});
            // Export from reopened combined master, not only from pre-combination files.
            var mergedGroup=findUnique(board,'Design Content');var tmp=remember(app.documents.add(b.width,b.height,72,'master-check-'+b.id,NewDocumentMode.RGB,DocumentFill.TRANSPARENT));
            activate(master);var duplicate=mergedGroup.duplicate(tmp,ElementPlacement.PLACEATBEGINNING);activate(tmp);var bg=findUnique(duplicate,'__canvas_background'),sb=bounds(bg);duplicate.translate(-sb[0],-sb[1]);
            var checkDir=new Folder(root.fsName+'/Master-Exports');checkDir.create();savePNG(tmp,checkDir.fsName+'/'+b.id+'.png');closeOwned(tmp);activate(master);
        }
        if(cfg.edit_test){
            var test=remember(master.duplicate('INDEPENDENT-EDIT-TEST',false));activate(test);
            // Test replacement of an existing native text layer as well as new content.
            var existing=null;
            var testBoard=findUnique(test,cfg.artboards[0].id),testContent=findUnique(testBoard,'Design Content');
            existing=findUnique(testContent,cfg.edit_test.replace_layer_id||'headline');if(existing.kind!==LayerKind.TEXT)throw Error('Edit test layer must be native text');var editedName=existing.name,originalFont=existing.textItem.font;requireFont(originalFont);existing.textItem.contents=cfg.edit_test.latin_text;
            var testParent=existing.parent,tx=cfg.artboards[0].origin[0]+12,ty=cfg.artboards[0].origin[1]+12;
            var eb=bounds(existing),available=cfg.artboards[0].width-24;if(eb[2]-eb[0]>available)existing.textItem.size=existing.textItem.size.as('px')*available/(eb[2]-eb[0]);move(existing,tx,ty+88);
            text({id:'__LATIN_TEST',text:cfg.edit_test.latin_text,font:cfg.edit_test.latin_font,size:24,x:tx,y:ty,color:'111111'},testParent);
            text({id:'__CJK_TEST',text:cfg.edit_test.cjk_text,font:cfg.edit_test.cjk_font,size:24,x:tx,y:ty+38,color:'111111'},testParent);
            var styleTests=[],sty=0;for(var usedFont in allFonts)if(allFonts.hasOwnProperty(usedFont)){var styleName='__FONT_STYLE_TEST_'+(++sty);text({id:styleName,text:cfg.edit_test.latin_text,font:usedFont,size:22,x:tx,y:ty+220+sty*34,color:'111111'},testParent);styleTests.push({layer:styleName,font:usedFont});}
            savePSD(test,root.fsName+'/INDEPENDENT-EDIT-TEST.psd');closeOwned(test);test=openOwned(root.fsName+'/INDEPENDENT-EDIT-TEST.psd');activate(test);
            var testTexts=texts(test,[]),latinOK=false,cjkOK=false,replaceOK=false;
            for(i=0;i<testTexts.length;i++){var tt=testTexts[i];if(tt.name==='__LATIN_TEST'&&tt.text===cfg.edit_test.latin_text&&tt.font===cfg.edit_test.latin_font)latinOK=true;if(tt.name==='__CJK_TEST'&&tt.text===cfg.edit_test.cjk_text&&tt.font===cfg.edit_test.cjk_font)cjkOK=true;if(tt.name===editedName&&tt.text===cfg.edit_test.latin_text&&tt.font===originalFont)replaceOK=true;}
            for(i=0;i<styleTests.length;i++){var styleOK=false;for(j=0;j<testTexts.length;j++)if(testTexts[j].name===styleTests[i].layer&&testTexts[j].font===styleTests[i].font&&testTexts[j].text===cfg.edit_test.latin_text)styleOK=true;if(!styleOK)throw Error('Font-style edit test failed '+styleTests[i].font);}
            if(!latinOK||!cjkOK||!replaceOK)throw Error('Independent edit/reopen content or font mismatch');
            savePNG(test,root.fsName+'/INDEPENDENT-EDIT-TEST.png');report.edit_test={reopened:true,new_latin:latinOK,new_cjk:cjkOK,replaced_existing:replaceOK,replaced_layer:editedName,original_font_preserved:originalFont,font_style_tests:styleTests,texts:testTexts,note:'Inspect rendered glyphs visually; string/font checks alone do not establish no fallback.'};closeOwned(test);
        }
        closeOwned(master);report.status='built_reopened_needs_visual_qa';log();return json(report);
    } catch(e) {
        report.status='failed';report.error=String(e);report.line=e.line||null;log();throw e;
    } finally {
        while(owned.length)closeOwned(owned[owned.length-1]);
        app.displayDialogs=oldDialogs;app.preferences.rulerUnits=oldRuler;app.preferences.typeUnits=oldType;
        if(oldActive)try{app.activeDocument=oldActive;}catch(ignore){}
    }
})();
