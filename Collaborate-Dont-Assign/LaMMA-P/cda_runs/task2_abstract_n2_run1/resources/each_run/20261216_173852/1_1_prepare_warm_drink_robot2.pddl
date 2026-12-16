(define (problem prepare_warm_drink_robot2)
   (:domain robot2)
   (:objects
     robot2 - robot
     cup - object
     bathroomShelf - object ; assuming a shelf where cup might be placed initially.
   )
   
   (:init 
     (at-location cup bathroomShelf)
     (at robot2 bathroomShelf)
     (not (inaction robot2))
   )
   
   (:goal 
     (and
       (holding robot2 cup)
       ; Add any additional goals related to preparing a warm drink here.
       ; For example, if the task is to switch on a kettle or clean the cup, include those predicates.
     )
   )
)