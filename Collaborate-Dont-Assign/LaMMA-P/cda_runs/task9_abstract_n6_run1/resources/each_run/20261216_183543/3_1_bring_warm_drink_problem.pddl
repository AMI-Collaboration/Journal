(define (problem bring_warm_drink_problem)
(:domain robot2)
(:objects
   kettle-object
   mug-object
   counterTop-object
   sinkBasin-object ; assuming mug is in sink basin as per hidden objects list
)

(:init
   ; Initial locations based on images and hidden objects list.
   at-location kettle counterTop 
   at-location mug sinkBasin 
   inaction(robot2) 
)

(:goal(and(switch-on(robot2 kettle))(holding(robot2 mug))))

)