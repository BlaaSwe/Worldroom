import esbuild from "esbuild";
await esbuild.build({entryPoints:["probe.jsx"],outdir:"public",bundle:true,minify:true,format:"esm",conditions:["production"],splitting:true,define:{"process.env.NODE_ENV":'"production"'},logLevel:"warning",loader:{".woff2":"file",".woff":"file",".ttf":"file"}});
