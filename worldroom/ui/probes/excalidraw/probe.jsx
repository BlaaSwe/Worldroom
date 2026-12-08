import React from "react";
import {createRoot} from "react-dom/client";
import {Excalidraw, CaptureUpdateAction, convertToExcalidrawElements, loadFromBlob, restoreElements, serializeAsJSON, exportToSvg} from "@excalidraw/excalidraw";
import "@excalidraw/excalidraw/index.css";
window.capture=CaptureUpdateAction;
window.editorTest={restoreElements,loadFromBlob,serializeAsJSON,exportToSvg,convert:convertToExcalidrawElements};
createRoot(document.getElementById("sheet")).render(React.createElement(Excalidraw,{excalidrawAPI:a=>window.api=a,validateEmbeddable:false,autofocus:true,onChange:(elements,state,files)=>{window.result={elements:elements.map(e=>({id:e.id,type:e.type,deleted:e.isDeleted,text:e.text})),files:Object.keys(files)};}}));
