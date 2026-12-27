library(lme4); library(pbkrtest); suppressMessages(library(nlme))
d=read.csv('shares.csv',row.names=1,check.names=FALSE); ty=setdiff(names(d),c('patient','MMR','Group','Side','TIL','batch'))
d$MMR=relevel(factor(d$MMR),ref='pMMR'); d$Group=relevel(factor(d$Group),ref='pMMR, no recurrence')
r=NULL
for(t in ty){ d$y=d[[t]]*100; m=suppressMessages(lmer(y~MMR+(1|patient),d,REML=TRUE)); m0=suppressMessages(lmer(y~1+(1|patient),d)); k=suppressMessages(KRmodcomp(m,m0)); b=summary(m)$coefficients[2,]
 vc=as.data.frame(VarCorr(m))$vcov; r=rbind(r,data.frame(type=t,eff=b[1],se=b[2],tau2=vc[1]/1e4,p31=2*pt(-abs(b[3]),31),pKR=k$stats$p.value,dfKR=k$stats$ddf,sing=isSingular(m)))}
r$q31=p.adjust(r$p31,'BH'); r$qKR=p.adjust(r$pKR,'BH'); print(cbind(type=r$type,round(r[,-1],6)),row.names=FALSE)
r=NULL
for(t in ty){ d$y=d[[t]]*100; m=suppressMessages(lmer(y~Group+(1|patient),d)); b=summary(m)$coefficients; for(i in 2:3) r=rbind(r,data.frame(type=t,g=rownames(b)[i],eff=b[i,1],se=b[i,2],p30=2*pt(-abs(b[i,3]),30)))}
r$q=p.adjust(r$p30,'BH'); r=r[order(r$q),]; r[,3:6]=round(r[,3:6],4); print(r,row.names=FALSE)
