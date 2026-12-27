"""Show a possible reason for a missing active WAL path. This does not infer a remote cause."""
import tempfile,subprocess,sys
from pathlib import Path
PROBE=r'''package main
import (
 "bytes"
 "fmt"
 "io"
 "os"
 "path/filepath"
 af "github.com/cometbft/cometbft/libs/autofile"
)
func must(err error) {if err!=nil { panic(err) }}
func need(ok bool) {if !ok {panic("WAL test")}}
func main() {
 dir,action:=os.Args[1],os.Args[2]
 path:=filepath.Join(dir,"wal")
 data:=bytes.Repeat([]byte("test frame\n"),1000000)
 if action=="rotate" {
    g,err:=af.OpenGroup(path);must(err)
    need(int64(len(data))>g.HeadSizeLimit())
    n,err:=g.Write(data);must(err);need(n==len(data))
    must(g.FlushAndSync())
    g.RotateFile()
    _,err=os.Stat(path);need(os.IsNotExist(err))
    os.Exit(0)
 }
 _,err:=os.Stat(path);need(os.IsNotExist(err))
 part,err:=os.ReadFile(path+".000");must(err)
 need(bytes.Equal(part,data))
 g,err:=af.OpenGroup(path);must(err)
 defer g.Close()
 r,err:=g.NewReader(0);must(err)
 defer r.Close()
 buf:=make([]byte,len(data))
 _,err=io.ReadFull(r,buf);must(err)
 need(bytes.Equal(buf,data))
 fmt.Println("Active WAL absent after rotation. Numbered segment and reopened read match",len(buf),"bytes.")
}
'''
def main(tree):
    with tempfile.TemporaryDirectory(prefix='rotation-')as d:
        d=Path(d);source=d/'rotation.go'
        source.write_text(PROBE,encoding='utf8',newline='\n')
        test=d/('rotation.exe'if sys.platform=='win32'else 'rotation')
        state=d/'data';state.mkdir()
        subprocess.run(['go','build','-mod=readonly','-o',str(test),str(source)],cwd=tree/'external/cometbft-v0.39.3',check=True)
        for op in ('rotate','read'):
            subprocess.run([test,state,op],cwd=d,check=True)
if __name__=='__main__':main(Path(sys.argv[1]).resolve())
