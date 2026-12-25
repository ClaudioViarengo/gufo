using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
public static class EvoQwenConverter44HC {
  class Tensor {
    public string Name;
    public long[] Dims; public long Offset,Length,NewOffset,NewLength;
    public uint Type;
    public bool Change,Head;
  }
  class Index {
    public List<Tensor> Rows=new List<Tensor>();
    public long Start,Size,MetaEnd,OutStart; public int Split;
    public int Alignment=32,Changes;
  }
  static void Require(bool ok,string s) {if(!ok) throw new InvalidDataException(s);}
  static long Align(long x,int a) {return checked((x+a-1)/a*a);}
  static void Skip(BinaryReader r,long n) {
    Require(n>=0 && n<=r.BaseStream.Length-r.BaseStream.Position,"GGUF troncato");
    if(n<=4096) {
      if(r.ReadBytes((int)n).Length!=n) throw new EndOfStreamException();
    } else r.BaseStream.Position+=n;
  }
  static string Name(BinaryReader r) {
    long n=r.ReadInt64();Require(n>=0&&n<=65536,"Lunghezza stringa non valida");
    return Encoding.UTF8.GetString(r.ReadBytes((int)n));
  }
  static void Value(BinaryReader r,uint type,long count) {
    Require(count>=0&&count<=100000000,"Array fuori limite");
    switch(type) {
      case 0:case 1:case 7: Skip(r,count);break;
      case 2:case 3: Skip(r,count*2);break;
      case 4:case 5:case 6: Skip(r,count*4);break;
      case 10:case 11:case 12: Skip(r,count*8);break;
      case 8: for(long i=0;i<count;i++) Skip(r,r.ReadInt64());break;
      default:throw new InvalidDataException("Metadato GGUF sconosciuto");
    }
  }
  static Index Parse(Stream f,bool dflash=false) {
    f.Position=0;
    var r=new BinaryReader(f,Encoding.UTF8,true);
    Require(r.ReadUInt32()==0x46554747 && r.ReadUInt32()==3,"Richiesto GGUF v3 little-endian");
    long nt=r.ReadInt64(),nk=r.ReadInt64();
    Require(nt>0&&nt<=5000&&nk>0&&nk<=100000,"Conteggi GGUF non validi");
    var ix=new Index();string arch="";
    for(long k=0;k<nk;k++){
      string key=Name(r);uint ty=r.ReadUInt32();
      if(key=="general.architecture"&&ty==8) arch=Name(r);
      else if(key=="general.alignment"&&ty==4) ix.Alignment=r.ReadInt32();
      else if(key=="split.count"&&ty==2) Require(r.ReadUInt16()==1,"GGUF multipart non supportato");
      else if(ty==9) Value(r,r.ReadUInt32(),r.ReadInt64());
      else Value(r,ty,1);
    }
    int a=ix.Alignment;
    Require(arch=="qwen4exp"&&a>0&&a<=65536&&(a&(a-1))==0,"Architettura o allineamento non previsto");
    var names=new HashSet<string>();
    ix.MetaEnd=f.Position; int gates=0;
    for(int i=0;i<nt;i++){
      var t=new Tensor(); t.Name=Name(r);
      Require(names.Add(t.Name),"Tensore duplicato");
      int rank=r.ReadInt32(); Require(rank>=1&&rank<=4,"Rango non valido");
      t.Dims=new long[rank]; long ne=1,cols=0;
      for(int j=0;j<rank;j++){
        long dim=r.ReadInt64(); Require(dim>0,"Dimensione nulla");
        t.Dims[j]=dim; if(j==0)cols=dim; ne=checked(ne*dim);
      }
      t.Type=r.ReadUInt32();t.Offset=r.ReadInt64();
      Require(t.Offset>=0&&t.Offset%a==0,"Offset non valido: "+t.Name);
      checked {
        switch(t.Type) {
          case 0:t.Length=ne*4;break;
          case 1:case 30:t.Length=ne*2;break;
          case 8:Require(cols%32==0,"Q8_0 non allineato");t.Length=ne/32*34;break;
          case 14:Require(cols%256==0,"Q6_K non allineato");t.Length=ne/256*210;break;
          default:throw new InvalidDataException("Variante diversa dal Q6_K previsto: "+t.Name+" tipo "+t.Type);
        }
      }
      bool gate=Regex.IsMatch(t.Name,@"^blk\.\d+\.ssm_(beta_alpha|beta|alpha)\.weight$");
      bool inject=Regex.IsMatch(t.Name,@"^blk\.\d+\.hc_(attn|ffn)_inject\.weight$");
      if(gate) {
        gates++;
        Require(t.Type==0 || t.Type==30 || t.Type==8 || t.Type==14,"Formato SSM non convertibile: "+t.Name);
      }
      // Gufo v0.44.0 weights.cpp Mixer: [down | inject] in row order.
      // device_model.cpp CopyF32 does not widen Q6_K. Keep down verbatim.
      if(t.Type==14 && Regex.IsMatch(t.Name,@"^blk[.][0-9]+[.]hc_(attn|ffn)_down_inject[.]weight$")) {
        Require(rank==2 && cols==8192 && t.Dims[1]==260,"Forma HC inattesa");
        string down=t.Name.Replace("_down_inject.","_down.");
        string tail=t.Name.Replace("_down_inject.","_inject.");
        Require(names.Add(down)&&names.Add(tail),"Duplicato HC");
        long prefix=cols/256*210*256;
        ix.Rows.Add(new Tensor{Name=down,Dims=new long[]{cols,256},Type=14,
          Offset=t.Offset,Length=prefix,NewLength=prefix});
        t.Name=tail;t.Offset=checked(t.Offset+prefix);t.Length-=prefix;
        t.Dims[1]=4;ne=cols*4;inject=true;ix.Split++;
      }
      t.Change=(gate||inject)&&t.Type==14;
      if(dflash && t.Name=="output.weight") {
        Require(t.Type==1 && rank==2 && cols==2048 && ne==2048L*248320,"Output F16 inatteso");
        t.Head=t.Change=true;
      }
      if(t.Change)ix.Changes++;
      t.NewLength=t.Head?checked(ne/32*34):t.Change?checked(ne*4):t.Length;
      ix.Rows.Add(t);
    }
    Require(gates>0 && names.Contains("token_embd.weight") && names.Contains("per_layer_token_embd.weight"),"Mancano tensori attesi: verificare modello e parti");
    ix.Start=Align(f.Position,a);
    Require(ix.Start<=268435456,"Intestazione troppo grande");
    ix.Rows.Sort((x,y)=>x.Offset.CompareTo(y.Offset));
    long prev=0,shift=0;
    foreach(var t in ix.Rows){
      Require(t.Offset>=prev&&t.Offset<=f.Length-ix.Start-t.Length,"Dati sovrapposti o incompleti: "+t.Name);
      t.NewOffset=checked(t.Offset+shift);
      if(t.Change)Require((t.NewLength-t.Length)%a==0,"Allineamento non supportato per questa conversione");
      if(t.Change)shift=checked(shift+Align(t.NewLength,a)-Align(t.Length,a));
      prev=checked(t.Offset+t.Length);
    }
    long head=ix.MetaEnd;
    foreach(var t in ix.Rows)head+=24+Encoding.UTF8.GetByteCount(t.Name)+8*t.Dims.Length;
    ix.OutStart=Align(head,a);
    ix.Size=checked(f.Length+shift+ix.OutStart-ix.Start);
    return ix;
  }
  static float Half(int x) {
    int e=(x>>10)&31,m=x&1023;
    Require(e!=31,"Scala Q6_K non finita");
    return (float)((x>=32768?-1:1)*(e==0?m:1024+m)*Math.Pow(2,e==0?-24:e-25));
  }
  // Q6_K to exact decoded F32. No additional quantization.
  public static void Recode(byte[] b,byte[] z,int blocks) {
    float[] v=new float[32];int dst=0;
    for(int n=0;n<blocks;n++){
      int p=n*210;
      float d=Half(b[p+208]+256*b[p+209]);
      for(int g=0;g<8;g++){

        for(int j=0;j<32;j++){
          int low=(b[p+64*(g/4)+32*(g%2)+j]>>(4*((g/2)%2)))&15;
          int high=(b[p+128+32*(g/4)+j]>>(2*(g%4)))&3;
          int sc=unchecked((sbyte)b[p+192+g*2+j/16]);
          v[j]=(d*sc)*((low|(high<<4))-32);
        }
        Buffer.BlockCopy(v,0,z,dst,128); dst+=128;
      }
    }
  }
  static void ReadAll(Stream s,byte[] data,int len){
    int i=0;while(i<len){int n=s.Read(data,i,len-i);if(n==0)throw new EndOfStreamException();i+=n;}
  }
  static void Emit(Stream o,SHA256 sha,byte[] b,int n){
    sha.TransformBlock(b,0,n,b,0);o.Write(b,0,n);
  }
  public static long[] Inspect(string source) {
    using(var f=new FileStream(source,FileMode.Open,FileAccess.Read,FileShare.Read,1048576)){
      Index ix=Parse(f);
      return new long[]{ix.Changes,ix.Size,ix.Rows.Count,ix.Split};
    }
  }
  // ggml Q8_0: one FP16 scale per 32 weights, round ties away from zero.
  static int ScaleHalf(float x) {
    double y=(double)x*16777216; int e=0;
    while(y>=2048){y*=0.5;e++;}
    return e*1024+(int)Math.Round(y,MidpointRounding.ToEven);
  }
  static void WriteHead(Stream f,Stream o,SHA256 sha,byte[] buf,byte[] z,long blocks){
    var values=new float[65536];
    for(int i=0;i<65536;i++)if((i&31744)!=31744)values[i]=Half(i);
    while(blocks>0){
      int n=(int)Math.Min(blocks,32768);ReadAll(f,buf,n*64);
      int pos=0, dst=0;
      for(int k=0;k<n;k++){
        float peak=0;
        for(int j=0;j<64;j+=2){
          int h=buf[pos+j]+256*buf[pos+j+1];
          Require((h&31744)!=31744,"F16 non finito");
          peak=Math.Max(peak,Math.Abs(values[h]));
        }
        float d=peak/127f, inv=d==0?0:1f/d;
        int scale=ScaleHalf(d);
        z[dst++]=(byte)(scale&255);z[dst++]=(byte)(scale>>8);
        for(int j=0;j<32;j++,pos+=2){
          float v=values[buf[pos]+256*buf[pos+1]]*inv;
          z[dst++]=unchecked((byte)(int)Math.Round(v,MidpointRounding.AwayFromZero));
        }
      }
      Emit(o,sha,z,dst);blocks-=n;
    }
  }
  public static string Run(string source,string dest) { return Run(source,dest,false); }
  public static string Run(string source,string dest,bool dflash) {
    string digest=null;
    using(var f=new FileStream(source,FileMode.Open,FileAccess.Read,FileShare.Read,1048576)){
      Index ix=Parse(f,dflash);
      if(dflash)Require(ix.Changes==113 && ix.Split==82 && ix.Rows.Exists(t=>t.Head),"Layout DFlash2 inatteso");
      Console.WriteLine("Tensori: {0}. Da convertire: {1}. Invariati: {2}.",ix.Rows.Count,ix.Changes,ix.Rows.Count-ix.Changes);
      Console.WriteLine("Copia: {0} byte ({1:F2} GiB). Differenza: {2} byte.",ix.Size,ix.Size/1073741824.0,ix.Size-f.Length);

      Require(ix.Changes>0,"Nessun tensore Q6_K da modificare.");
      if(File.Exists(dest)) throw new IOException("Destinazione gia esistente.");
      Directory.CreateDirectory(Path.GetDirectoryName(dest));
      var drive=new DriveInfo(Path.GetPathRoot(dest));
      Require(drive.AvailableFreeSpace>=ix.Size+67108864L,"Spazio libero insufficiente per la copia");
      string tmp=dest+"."+Guid.NewGuid().ToString("N")+".part";
      bool owned=false;
      try {
        using(var o=new FileStream(tmp,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.None,1048576))
        using(var sha=SHA256.Create()){
          owned=true;
          byte[] h=new byte[(int)ix.MetaEnd];f.Position=0;ReadAll(f,h,h.Length);
          Buffer.BlockCopy(BitConverter.GetBytes((long)ix.Rows.Count),0,h,8,8);
          using(var mem=new MemoryStream()) {
            var writer=new BinaryWriter(mem,Encoding.UTF8,true);
            writer.Write(h);
            foreach(var t in ix.Rows) {
              var name=Encoding.UTF8.GetBytes(t.Name);
              writer.Write((long)name.Length);writer.Write(name);writer.Write(t.Dims.Length);
              foreach(long dim in t.Dims)writer.Write(dim);
              writer.Write(t.Head?8u:t.Change?0u:t.Type);writer.Write(t.NewOffset);
            }
            writer.Flush();Require(mem.Position<=ix.OutStart,"Intestazione errata");
            mem.SetLength(ix.OutStart);Emit(o,sha,mem.GetBuffer(),(int)ix.OutStart);
          }
          f.Position=ix.Start;
          byte[] buf=new byte[8388608],z=new byte[4096*1024];
          long mark=0;
          foreach(var t in ix.Rows){
            if(!t.Change)continue;
            long left=ix.Start+t.Offset-f.Position;
            while(left>0){
              int n=(int)Math.Min(left,buf.Length);ReadAll(f,buf,n);Emit(o,sha,buf,n);left-=n;
              if(f.Position>=mark){Console.WriteLine("Copia {0:P0}",(double)f.Position/f.Length);mark=f.Position+2147483648L;}
            }
            Require(o.Position==ix.OutStart+t.NewOffset,"Offset destinazione errato");
            if(t.Head){WriteHead(f,o,sha,buf,z,t.Length/64);continue;}
            for(long blocks=t.Length/210;blocks>0;){
              int n=(int)Math.Min(blocks,4096);ReadAll(f,buf,210*n);Recode(buf,z,n);Emit(o,sha,z,1024*n);blocks-=n;
            }
          }
          while(f.Position<f.Length){
            int n=(int)Math.Min(f.Length-f.Position,buf.Length);ReadAll(f,buf,n);Emit(o,sha,buf,n);
          }
          sha.TransformFinalBlock(new byte[0],0,0);
          o.Flush(true);Require(o.Length==ix.Size,"Dimensione errata");
          var verify=Parse(o);
          Require(verify.Changes==0 && verify.Rows.Count==ix.Rows.Count,"Conversione incompleta");
          Console.WriteLine("Verifica integrale SHA-256 della copia...");
          o.Position=0;
          using(var check=SHA256.Create()){
            string hash=BitConverter.ToString(check.ComputeHash(o)).Replace("-","");
            Require(hash==BitConverter.ToString(sha.Hash).Replace("-",""),"Errore durante la scrittura");
            digest=hash;Console.WriteLine("SHA-256: "+hash);
          }
        }
        File.Move(tmp,dest);owned=false;
        Console.WriteLine("Copia verificata: "+dest);return digest;
      } finally { if(owned && File.Exists(tmp))File.Delete(tmp); }
    }
  }

  // AtomicChat already has compatible HC weights. Preserve header order and padding.
  public static void Atomic(string source,string dest,bool vision) {
    using(var f=File.OpenRead(source))
    using(var sha=SHA256.Create()){
      var r=new BinaryReader(f);
      Require(r.ReadUInt32()==0x46554747 && r.ReadUInt32()==3,"GGUF v3 required");
      long nt=r.ReadInt64(),nk=r.ReadInt64();
      Require(nt>0&&nt<5000&&nk>0&&nk<100000,"Invalid header");
      for(int k=0;k<nk;k++){
        Name(r);uint ty=r.ReadUInt32();
        if(ty==9)Value(r,r.ReadUInt32(),r.ReadInt64());else Value(r,ty,1);
      }
      var rows=new List<Tensor>();
      for(int i=0;i<nt;i++){
        var t=new Tensor{Name=Name(r)};
        int rank=r.ReadInt32();long n=1;
        Require(rank>0&&rank<=4,"Invalid rank");
        for(int j=0;j<rank;j++)n=checked(n*r.ReadInt64());
        t.NewOffset=f.Position; // location of type and offset fields
        t.Type=r.ReadUInt32();t.Offset=r.ReadInt64();
        t.Change=vision?t.Type==1:t.Name=="output.weight";
        if(t.Change){
          Require(t.Type==1 && (vision||n==2048L*248320),"Invalid F16 tensor");
          t.Length=n*2;
          t.Type=!vision?8u:t.Name.StartsWith("v.patch_embd.weight",StringComparison.Ordinal)?0u:30u;
          t.NewLength=t.Type==8?n/32*34:t.Type==0?n*4:n*2;
        }
        rows.Add(t);
      }
      rows.Sort((x,y)=>x.Offset.CompareTo(y.Offset));
      Require(rows.FindAll(t=>t.Change).Count==(vision?112:1),"Unexpected tensor layout");
      var header=new byte[Align(f.Position,32)];
      f.Position=0;ReadAll(f,header,header.Length);
      long shift=0;
      foreach(var t in rows){
        Buffer.BlockCopy(BitConverter.GetBytes(t.Type),0,header,(int)t.NewOffset,4);
        Buffer.BlockCopy(BitConverter.GetBytes(t.Offset+shift),0,header,(int)t.NewOffset+4,8);
        shift+=t.NewLength-t.Length;
      }
      var lut=new uint[65536];
      if(vision)for(int i=0;i<65536;i++)if((i&31744)!=31744)
        lut[i]=i==32768?0x80000000u:BitConverter.ToUInt32(BitConverter.GetBytes(Half(i)),0);
      byte[] buf=new byte[4194304],z=new byte[8388608];
      using(var o=new FileStream(dest,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
        o.Write(header,0,header.Length);
        foreach(var t in rows){
          if(!t.Change)continue;
          long gap=header.Length+t.Offset-f.Position;
          Require(gap>=0,"Overlapping tensors");
          while(gap>0){int n=(int)Math.Min(buf.Length,gap);ReadAll(f,buf,n);o.Write(buf,0,n);gap-=n;}
          if(!vision){WriteHead(f,o,sha,buf,z,t.Length/64);continue;}
          for(long left=t.Length;left>0;){
            int n=(int)Math.Min(buf.Length,left);ReadAll(f,buf,n);left-=n;
            int k=0;
            for(int j=0;j<n;j+=2){
              uint v=lut[buf[j]+256*buf[j+1]];
              if(t.Type==30)v=(v+32767u+((v>>16)&1u))>>16;
              z[k++]=(byte)v;z[k++]=(byte)(v>>8);
              if(t.Type==0){z[k++]=(byte)(v>>16);z[k++]=(byte)(v>>24);}
            }
            o.Write(z,0,k);
          }
        }
        f.CopyTo(o,buf.Length);Require(o.Length==f.Length+shift,"Incorrect output size");o.Flush(true);
      }
    }
  }
}
